"""Entrada remota (SSH com `command=` forçado) e o modo remoto do pipeline.

Duas partes pequenas:

* `active()` / `origin()`: o modo remoto é uma variável de ambiente que só o
  `marque-remoto` define no processo filho (`MARQUE_ORIGEM=remoto`). Ela só
  deixa o Marque mais rígido, então definir à mão não abre nada.
* `handle()`: aceita APENAS `texto <pedido>` e `status`, sem passar nada por
  shell, e devolve (código de saída, dicionário JSON).

Códigos de saída (estáveis): 0 ok · 1 falha · 2 uso inválido ·
3 aguardando confirmação ou resposta no PC · 4 bloqueado pelo guard ·
5 ocupado · 6 sem resultado (o estado não mudou ou deu tempo esgotado).
"""

import json
import os
import subprocess
import sys
import unicodedata
from pathlib import Path

from . import guard, state

ENV = "MARQUE_ORIGEM"
REMOTE = "remoto"

OK, FAIL, USAGE, WAITING, BLOCKED, BUSY, NO_RESULT = 0, 1, 2, 3, 4, 5, 6

MAX_REQUEST = 500        # caracteres do pedido
MAX_OUTPUT = 1000        # caracteres da mensagem devolvida
TIMEOUT = 300            # segundos para o `marque texto` terminar
# Sem uso em linguagem natural; fecham a porta para entradas com cara de shell.
FORBIDDEN = frozenset("`$;|<>\\")
BUSY_PHASES = frozenset({state.LISTENING, state.TRANSCRIBING, state.THINKING,
                         state.EXECUTING, state.CONFIRM, state.ASK})
MARQUE_BIN = Path(__file__).resolve().parent.parent / "bin" / "marque"


def active():
    return os.environ.get(ENV) == REMOTE


def origin():
    return REMOTE if active() else "voz"


class Refused(Exception):
    """Entrada recusada (código 2); a mensagem não repete a entrada."""


def parse(original):
    """`texto <pedido>` -> ("texto", pedido); `status` -> ("status", None)."""
    if not isinstance(original, str) or not original.strip():
        raise Refused("nenhum comando; use: texto <pedido> | status")
    if any(unicodedata.category(ch).startswith("C") for ch in original):
        raise Refused("caractere de controle (nova linha, tab, invisível) não é aceito")
    command, _, rest = original.strip().partition(" ")
    rest = rest.strip()
    if command == "status":
        if rest:
            raise Refused("status não recebe argumentos")
        return "status", None
    if command == "texto":
        if not rest:
            raise Refused("uso: texto <pedido>")
        if len(rest) > MAX_REQUEST:
            raise Refused(f"pedido longo demais (máximo {MAX_REQUEST} caracteres)")
        if FORBIDDEN & set(rest):
            raise Refused("o pedido tem caractere de shell não aceito ( ` $ ; | < > \\ )")
        return "texto", rest
    raise Refused("comando não permitido; use: texto <pedido> | status")


def view(data):
    """Recorte seguro do estado: fase, mensagem e ações com risco e motivo."""
    actions = [{"descricao": str(a.get("descricao", "")), "risco": a.get("risco", ""), "motivo": a.get("motivo", "")}
               for a in data.get("acoes") or [] if isinstance(a, dict)]
    risks = [a["risco"] for a in actions]
    reason = ""
    if risks:
        worst = guard.worst([r for r in risks if r in (guard.LOW, guard.MEDIUM, guard.HIGH, guard.BLOCKED)])
        reason = next((a["motivo"] for a in actions if a["risco"] == worst and worst != guard.LOW), "")
    return {"fase": data.get("fase") or state.IDLE, "mensagem": str(data.get("mensagem") or "")[:MAX_OUTPUT],
            "acoes": actions, "riscos": risks, "motivo": reason}


def outcome(data):
    """(código, resultado) de um estado final do pedido."""
    phase, risks = data.get("fase"), view(data)["riscos"]
    if phase == state.DONE:
        return OK, "ok"
    if phase in (state.CONFIRM, state.ASK):
        return WAITING, "aguardando"
    if phase == state.ERROR:
        return (BLOCKED, "bloqueado") if guard.BLOCKED in risks else (FAIL, "erro")
    return NO_RESULT, "sem_resultado"


def _payload(code, result, data=None, **extra):
    body = {"ok": code == OK, "codigo": code, "resultado": result}
    body.update(view(data) if data is not None else {})
    body.update(extra)
    return code, body


def _env():
    """Ambiente do filho: modo remoto ligado e o mínimo de sessão que uma
    conexão SSH não traz (para o aviso no PC funcionar)."""
    env = {k: v for k, v in os.environ.items() if k != "SSH_ORIGINAL_COMMAND"}
    env[ENV] = REMOTE
    runtime = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    bus = Path(runtime) / "bus"
    if "DBUS_SESSION_BUS_ADDRESS" not in env and bus.exists():
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    return env


def _run_text(request, marque_bin, runner, timeout):
    current = state.read()
    if state.load_pending() or current.get("fase") in BUSY_PHASES:
        return _payload(BUSY, "ocupado", current or {"fase": state.IDLE},
                        erro="há um pedido em andamento ou aguardando no PC; tente depois")
    before = current.get("seq")
    argv = [sys.executable, str(marque_bin), "texto", request]  # lista: nunca passa por shell
    env = _env()
    try:
        proc = runner(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        local = {k: v for k, v in env.items() if k != ENV}  # limpeza do próprio pedido: não é remota
        runner([sys.executable, str(marque_bin), "cancelar"], env=local, stdin=subprocess.DEVNULL,
               capture_output=True, text=True, timeout=30, check=False)
        return _payload(NO_RESULT, "tempo_esgotado", state.read(), erro=f"sem resposta em {timeout}s; pedido cancelado")
    except OSError as exc:
        return _payload(FAIL, "erro", erro=f"não consegui rodar o marque: {type(exc).__name__}")
    if proc.returncode == BUSY:
        return _payload(BUSY, "ocupado", state.read(), erro="já havia um pedido em andamento")
    if proc.returncode != 0:
        return _payload(FAIL, "erro", erro=(proc.stderr or "").strip()[-300:] or f"marque saiu com {proc.returncode}")
    after = state.read()
    if not after or after.get("seq") == before:
        return _payload(NO_RESULT, "sem_resultado", after or None,
                        erro="o pedido não gerou resultado (recusado pelo modo remoto?)")
    code, result = outcome(after)
    return _payload(code, result, after)


def handle(original, marque_bin=MARQUE_BIN, runner=subprocess.run, timeout=TIMEOUT):
    """Ponto de entrada: `original` é o $SSH_ORIGINAL_COMMAND. Devolve (código, dict)."""
    try:
        command, request = parse(original)
    except Refused as exc:
        return _payload(USAGE, "uso", erro=str(exc))
    if command == "status":
        return _payload(OK, "status", state.read() or {"fase": state.IDLE})
    return _run_text(request, marque_bin, runner, timeout)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    code, body = handle(os.environ.get("SSH_ORIGINAL_COMMAND"))
    print(json.dumps(body, ensure_ascii=False))
    return code
