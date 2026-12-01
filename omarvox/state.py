"""Estado compartilhado com o QML e plano pendente.

O QML só lê `state.json`; toda escrita é atômica (arquivo temporário +
rename), então o shell nunca vê um JSON pela metade.
"""

import json
import os
import subprocess
import time

from . import config, consumo, paths

# Fases que o QML conhece.
IDLE = "parado"
LISTENING = "ouvindo"
TRANSCRIBING = "transcrevendo"
THINKING = "pensando"
EXECUTING = "executando"
CONFIRM = "confirmar"
ASK = "perguntar"
DONE = "concluido"
ERROR = "erro"


def _atomic_write(path, data):
    paths.ensure_dirs()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    # 0600 desde a criação (sem janela com a umask do usuário), e nunca por link.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)


def read():
    try:
        data = json.loads(paths.STATE_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


LISTENER_UNIT = "omarvox-escuta.service"


def listener_active():
    result = subprocess.run(["systemctl", "--user", "is-active", LISTENER_UNIT],
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() == "active"


def providers_view():
    """Provedores desta máquina com o resultado do último teste, para o painel."""
    from . import agent  # import tardio: agent é pesado e só aqui precisa dele
    from . import modelos
    probe = agent.load_probe()
    catalog = modelos.load()
    cfg = config.load()
    hidden = set(cfg.get("ocultos") or [])
    view = []
    for provider in agent.available():
        result = probe.get(provider, {})
        status = result.get("codigo") or ("ready" if result.get("ok") else "failed") if result else "untested"
        view.append({"id": provider, "nome": config.label(provider), "status": status,
                     "ms": result.get("ms", 0), "erro": result.get("erro", "")[:160],
                     "oculto": provider in hidden, "modelo": cfg["modelos"].get(provider) or "",
                     "modelos": catalog.get(provider, [])})
    return view


def write(fase,mensagem="", ouvido=None, acoes=None, seq=None):
    previous = read()
    cfg = config.load()
    data = {
        "fase": fase,
        "mensagem": mensagem,
        "ouvido": previous.get("ouvido", "") if ouvido is None else ouvido,
        "acoes": acoes or [],
        "provedor": cfg["provedor"],
        "nomes": cfg["nomes"],
        "provedores": providers_view(),
        "escuta": listener_active(),
        "testando": paths.PROBING.exists(),
        "consumo": consumo.view(),
        "seq": seq or int(time.time() * 1000),
    }
    _atomic_write(paths.STATE_FILE, data)
    return data


def refresh():
    """Reescreve o estado atual (mesmo seq) para o QML ver provedor e escuta novos."""
    current = read()
    write(current.get("fase", IDLE), current.get("mensagem", ""),
          current.get("ouvido", ""), current.get("acoes", []), current.get("seq"))


def load_pending():
    try:
        data = json.loads(paths.PENDING_FILE.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def save_pending(data):
    _atomic_write(paths.PENDING_FILE, data)


def clear_pending():
    try:
        paths.PENDING_FILE.unlink()
    except FileNotFoundError:
        pass
