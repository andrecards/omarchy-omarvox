"""Caminhos do Marque: estado volátil, configuração e log."""

import os
from pathlib import Path

HOME = Path.home()
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "marque"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "marque"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "marque"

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


def ensure_dirs():
    RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)  # histórico e consumo são só seus
