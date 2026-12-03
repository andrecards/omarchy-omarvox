"""Ativação por voz: escuta o microfone e reage à palavra "Omarvox".

Roda como serviço systemd de usuário (omarvox-escuta.service). O áudio fica só
na memória: um detector de fala por energia corta trechos falados, e só esses
trechos vão para o Hex (local). Um trecho só vira pedido se começar com
"Omarvox"; o resto é descartado sem registro.

- "Omarvox, abra o terminal" numa frase só: executa direto.
- "Omarvox" sozinho: mostra "Pode falar…" e o próximo trecho é o pedido.
- Com uma pergunta na tela, a resposta não precisa de "Omarvox".
- Confirmação de comando exige clique na tela ou `omarvox confirmar --hash`, nunca só voz.
"""

import array
import fcntl
import math
import os
import signal
import subprocess
import sys
import time
import wave
from collections import deque
from pathlib import Path

from . import audio, config, paths, state
from .i18n import t as tr
from .text import split_wake

RATE = 16000
FRAME = 480                  # 30 ms
FRAME_BYTES = FRAME * 2
START_FRAMES = 4             # 120 ms de fala para abrir um trecho
END_FRAMES = 23              # 700 ms de silêncio fecham o trecho
PREROLL_FRAMES = 10          # 300 ms antes do início, para não cortar o "Mar"
MIN_SEGMENT = 0.35           # s
MAX_SEGMENT = 10.0           # s
FOLLOW_UP = 8.0              # s para falar o pedido depois de "Omarvox"
ANSWER_WINDOW = 60.0         # s em que uma pergunta aceita resposta sem "Omarvox"
SEGMENT_WAV = paths.RUNTIME / "escuta.wav"
CLI = str(Path(__file__).resolve().parent.parent / "bin" / "omarvox")
# OMARVOX_DEBUG=1 registra cada trecho (duração, volume, texto) no journal.
# Desligado por padrão: o que não começa com "Omarvox" não é guardado.
DEBUG = os.environ.get("OMARVOX_DEBUG") == "1"


def debug(*parts):
    if DEBUG:
        print("[escuta]", *parts, file=sys.stderr, flush=True)


def rms(frame):
    samples = array.array("h", frame)
    return math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0


class Segmenter:
    """Detector de fala por energia com piso de ruído adaptativo."""

    def __init__(self, end_frames=END_FRAMES, max_seconds=MAX_SEGMENT):
        self.end_frames = end_frames
        self.max_seconds = max_seconds
        self.noise = 200.0
        self.preroll = deque(maxlen=PREROLL_FRAMES)
        self.frames = []
        self.loud = 0
        self.quiet = 0
        self.active = False

    def threshold(self):
        return max(260.0, self.noise * 2.4)

    def push(self, frame):
        """Devolve os bytes de um trecho falado quando ele termina."""
        level = rms(frame)
        speaking = level > self.threshold()
        if not self.active:
            if not speaking:
                self.noise = 0.95 * self.noise + 0.05 * level
            self.preroll.append(frame)
            self.loud = self.loud + 1 if speaking else 0
            if self.loud >= START_FRAMES:
                self.active, self.quiet = True, 0
                self.frames = list(self.preroll)
            return None
        self.frames.append(frame)
        self.quiet = 0 if speaking else self.quiet + 1
        if self.quiet >= self.end_frames or len(self.frames) * FRAME / RATE >= self.max_seconds:
            data = b"".join(self.frames)
            self.active, self.loud, self.frames = False, 0, []
            self.preroll.clear()
            return data
        return None


def _write_wav(data):
    paths.ensure_dirs()
    with wave.open(str(SEGMENT_WAV), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(data)


def _transcribe(data):
    _write_wav(data)
    try:
        return audio.transcribe(SEGMENT_WAV)
    except (audio.AudioError, OSError, subprocess.SubprocessError):
        return ""
    finally:
        SEGMENT_WAV.unlink(missing_ok=True)


def _run_text(spoken):
    """Executa fora deste processo, para a escuta não parar durante a IA."""
    subprocess.Popen([sys.executable, CLI, "texto", spoken], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


class Listener:
    def __init__(self):
        self.awaiting_until = 0.0

    def busy(self):
        """Gravação do atalho ou um turno em andamento: não atrapalha."""
        if audio.recorder_pid():
            return True
        return state.read().get("fase") in (state.LISTENING, state.TRANSCRIBING,
                                             state.THINKING, state.EXECUTING)

    def waiting_answer(self):
        current = state.read()
        if current.get("fase") != state.ASK:
            return False
        return time.time() - current.get("seq", 0) / 1000 < ANSWER_WINDOW

    def on_segment(self, data):
        seconds = len(data) / 2 / RATE
        debug(f"trecho {seconds:.2f}s rms={rms(data):.0f}")
        if seconds < MIN_SEGMENT:
            return
        now = time.monotonic()
        if self.awaiting_until > now:
            self.awaiting_until = 0.0
            spoken = _transcribe(data)
            if spoken:
                _run_text(spoken)
            else:
                state.write(state.IDLE, "", "")
            return
        if self.busy():
            debug("ocupado: ignorado")
            return
        answering = self.waiting_answer()
        spoken = _transcribe(data)
        called, rest = split_wake(spoken, config.load()["nomes"])
        debug(f"ouviu {spoken!r} chamou={called} respondendo={answering}")
        if not spoken:
            return
        if answering and not called:
            _run_text(spoken)
        elif called and len(rest) >= 2:
            _run_text(rest)
        elif called:
            self.awaiting_until = now + FOLLOW_UP
            state.write(state.LISTENING, tr("speak_now"), "")

    def tick(self):
        """Desiste do "Pode falar…" se nada veio a tempo."""
        if self.awaiting_until and time.monotonic() > self.awaiting_until:
            self.awaiting_until = 0.0
            if state.read().get("fase") == state.LISTENING and not audio.recorder_pid():
                state.write(state.IDLE, "", "")


def run():
    paths.ensure_dirs()
    # Uma escuta só: duas disputariam o Hex e executariam o pedido duas vezes.
    lock = open(paths.RUNTIME / "escuta.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("outra escuta do Omarvox já está rodando")
    recorder = subprocess.Popen(
        ["pw-record", *audio.target_args(), "--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def stop(*_):
        recorder.terminate()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    segmenter, listener = Segmenter(), Listener()
    pending = b""
    while True:
        chunk = recorder.stdout.read(FRAME_BYTES * 4)
        if not chunk:
            raise SystemExit("pw-record parou")
        pending += chunk
        while len(pending) >= FRAME_BYTES:
            frame, pending = pending[:FRAME_BYTES], pending[FRAME_BYTES:]
            segment = segmenter.push(frame)
            if segment:
                listener.on_segment(segment)
        listener.tick()


def service(action):
    """liga | desliga | alterna a escuta; devolve se ficou ligada."""
    if action == "alterna":
        action = "desliga" if state.listener_active() else "liga"
    if action == "liga":
        subprocess.run(["systemctl", "--user", "enable", "--now", state.LISTENER_UNIT], check=False)
    elif action == "desliga":
        subprocess.run(["systemctl", "--user", "disable", "--now", state.LISTENER_UNIT], check=False)
    state.refresh()
    return state.listener_active()
