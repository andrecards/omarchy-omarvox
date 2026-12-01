"""Caminhos do Omarvox: estado volátil, configuração e log."""

import os
from pathlib import Path

HOME = Path.home()
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "omarvox"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "omarvox"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "omarvox"

STATE_FILE = RUNTIME / "state.json"        # lido pelo QML
PENDING_FILE = RUNTIME / "pending.json"    # plano aguardando confirmação ou resposta
RECORDER_PID = RUNTIME / "recorder.pid"
PIPELINE_PID = RUNTIME / "pipeline.pid"
AGENT_PID = RUNTIME / "agent.pid"
LOCK_FILE = RUNTIME / "pipeline.lock"
WAV_FILE = RUNTIME / "gravacao.wav"
PROBING = RUNTIME / "testando"             # existe enquanto os provedores são testados
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_FILE = STATE_DIR / "historico.jsonl"


def _private_dir(path):
    """Cria a pasta (0700) e, se ela já existia aberta, aperta para 0700. Tudo pelo
    descritor aberto com O_NOFOLLOW: link simbólico ou pasta de outro usuário é recusado
    (falha, não segue), e não há janela entre conferir e apertar."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise OSError(exc.errno, f"pasta do Omarvox recusada (link simbólico ou ilegível): {path}") from None
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid():
            raise PermissionError(f"pasta do Omarvox não é sua: {path}")
        if info.st_mode & 0o077:
            os.fchmod(fd, 0o700)
    finally:
        os.close(fd)


def ensure_dirs():
    """Pasta de runtime (state.json, pending.json, lock) e de estado (histórico) só suas."""
    _private_dir(RUNTIME)
    _private_dir(STATE_DIR)
