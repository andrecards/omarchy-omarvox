"""Gravação com pw-record e transcrição com o Hex."""

import array
import json
import math
import os
import signal
import subprocess
import sys
import wave
from pathlib import Path

from . import config, i18n, paths
from .i18n import t as tr

MIN_SECONDS = 0.5
# RMS mínimo (de 32768). Abaixo disso é silêncio, e o modelo inventa frases
# ("See ya.") em silêncio.
MIN_RMS = 120


class AudioError(Exception):
    pass


def _alive_recorder(pid):
    """O processo `omarvox gravar` ainda está vivo (e não é outro com o mesmo PID)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            return b"gravar" in handle.read()
    except OSError:
        return False


def recorder_pid():
    try:
        pid = int(paths.RECORDER_PID.read_text())
    except (OSError, ValueError):
        return None
    return pid if _alive_recorder(pid) else None


def target_args():
    """`--target <microfone>` se configurado (OMARVOX_MICROFONE sobrepõe, para testes)."""
    target = os.environ.get("OMARVOX_MICROFONE") or config.load().get("microfone") or ""
    return ["--target", target] if target else []


CLI = str(Path(__file__).resolve().parent.parent / "bin" / "omarvox")


def start():
    """Começa a gravar um pedido; o gravador para sozinho no silêncio."""
    if recorder_pid():
        return False
    paths.ensure_dirs()
    paths.WAV_FILE.unlink(missing_ok=True)
    proc = subprocess.Popen([sys.executable, "-B", CLI, "gravar"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    paths.RECORDER_PID.write_text(str(proc.pid))
    return True


def finish():
    """Termina a gravação agora; o gravador transcreve e executa. True se havia uma."""
    pid = recorder_pid()
    if not pid:
        return False
    os.kill(pid, signal.SIGUSR1)
    return True


def abort():
    """Descarta a gravação em curso, se houver."""
    pid = recorder_pid()
    if pid:
        os.kill(pid, signal.SIGTERM)
    paths.RECORDER_PID.unlink(missing_ok=True)


def measure(path):
    """(segundos, rms) do WAV mono 16 bits."""
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.readframes(handle.getnframes())
            rate = handle.getframerate()
            width = handle.getsampwidth()
    except (OSError, EOFError, wave.Error) as exc:
        raise AudioError(tr("empty_recording")) from exc
    if width != 2 or not frames:
        return 0.0, 0.0
    samples = array.array("h", frames)
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    return len(samples) / rate, rms


def transcribe(path, language=None):
    seconds, rms = measure(path)
    if seconds < MIN_SECONDS:
        raise AudioError(tr("too_short"))
    if rms < MIN_RMS:
        raise AudioError(tr("heard_nothing"))
    language = language or config.load().get("idioma") or i18n.language().split("-")[0]
    result = subprocess.run(["hex", "transcribe", "--json", "--language", language, str(path)],
                            capture_output=True, text=True, timeout=120)
    try:
        reply = json.loads(result.stdout)
    except ValueError as exc:
        if result.returncode == 3:
            raise AudioError(tr("hex_closed")) from exc
        raise AudioError(tr("hex_silent")) from exc
    if reply.get("status") != "transcript":
        if reply.get("code") == "disabled":
            raise AudioError(tr("hex_enable"))
        message = str(reply.get("message") or "")
        if "no speech" in message.lower():
            raise AudioError(tr("heard_nothing"))
        raise AudioError((message or tr("hex_silent"))[:200])
    return str(reply.get("text") or "").strip()
