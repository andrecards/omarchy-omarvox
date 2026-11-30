"""Grava um pedido e para sozinho quando a pessoa se cala.

Roda como processo próprio (`omarvox gravar`), iniciado pelo atalho, pelo
clique no ícone ou pelo botão "Falar agora":

- espera a fala começar (até NO_SPEECH segundos; senão avisa que não ouviu);
- depois que começou, termina após END_SILENCE de silêncio ou MAX_SECONDS;
- SIGUSR1 ("parar" / apertar de novo) termina na hora com o que já gravou;
- SIGTERM ("cancelar") descarta tudo.

Ao terminar, transcreve e executa o pedido no mesmo processo.
"""

import os
import signal
import subprocess
import sys
import time
import wave

from . import audio, paths, state
from .escuta import FRAME, FRAME_BYTES, PREROLL_FRAMES, RATE, Segmenter
from .i18n import t as tr

END_SILENCE = 1.0     # s de silêncio que fecham o pedido
NO_SPEECH = 8.0       # s esperando a fala começar
MAX_SECONDS = 25.0    # teto de um pedido


class _Flags:
    finish = False
    abort = False


def _write_wav(data):
    paths.ensure_dirs()
    with wave.open(str(paths.WAV_FILE), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(data)


def capture():
    """Grava até o silêncio. Devolve os bytes PCM do pedido, ou None se nada foi falado."""
    flags = _Flags()
    signal.signal(signal.SIGUSR1, lambda *_: setattr(flags, "finish", True))
    signal.signal(signal.SIGTERM, lambda *_: setattr(flags, "abort", True))
    recorder = subprocess.Popen(
        ["pw-record", *audio.target_args(), "--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    segmenter = Segmenter(end_frames=int(END_SILENCE * RATE / FRAME), max_seconds=MAX_SECONDS)
    frames, speech_at = [], None
    started = time.monotonic()

    def so_far():
        # Parada manual ou tempo esgotado: tudo desde pouco antes da fala.
        start = max(0, (speech_at or 0) - PREROLL_FRAMES)
        return b"".join(frames[start:]) or None

    try:
        pending = b""
        while True:
            if flags.abort:
                return None
            if flags.finish:
                return so_far()
            chunk = recorder.stdout.read(FRAME_BYTES * 2)
            if not chunk:
                return so_far() if speech_at is not None else None
            pending += chunk
            while len(pending) >= FRAME_BYTES:
                frame, pending = pending[:FRAME_BYTES], pending[FRAME_BYTES:]
                frames.append(frame)
                segment = segmenter.push(frame)
                if segmenter.active and speech_at is None:
                    speech_at = len(frames) - 1
                if segment:
                    return segment
            if speech_at is None and time.monotonic() - started > NO_SPEECH:
                return None
    finally:
        recorder.terminate()
        try:
            recorder.wait(timeout=2)
        except subprocess.TimeoutExpired:
            recorder.kill()


def run():
    """Processo `omarvox gravar`: grava, transcreve e executa."""
    from . import pipeline  # import tardio: pipeline importa este módulo
    paths.ensure_dirs()
    paths.RECORDER_PID.write_text(str(os.getpid()))
    try:
        data = capture()
    finally:
        paths.RECORDER_PID.unlink(missing_ok=True)
    if data is None:
        current = state.read().get("fase")
        if current == state.LISTENING:
            state.write(state.ERROR, tr("heard_nothing"), "")
        return 0
    _write_wav(data)
    pipeline.process_recording()
    return 0


if __name__ == "__main__":
    sys.exit(run())
