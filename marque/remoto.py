"""Entrada remota (SSH com `command=` forçado) e o modo remoto do pipeline.

Duas partes pequenas:

* `active()` / `origin()`: o modo remoto é uma variável de ambiente que só o
  `marque-remoto` define no processo filho (`MARQUE_ORIGEM=remoto`). Ela só
  deixa o Marque mais rígido, então definir à mão não abre nada.
* `handle()`: aceita APENAS `texto <pedido>` e `status`, sem passar nada por
  shell, e devolve (código de saída, dicionário JSON).

Códigos de saída (estáveis; os mesmos de `marque texto`, que os decide):
0 ok · 1 falha · 2 uso inválido · 3 aguardando confirmação ou resposta no PC ·
4 bloqueado pelo guard · 5 ocupado (outro pedido em andamento) ·
6 sem resultado (recusado pelo modo remoto, ou tempo esgotado).
O código vem do filho; o estado só enfeita o JSON, nunca decide.
"""

import json
import os
import subprocess
import sys
import unicodedata
from pathlib import Path

from . import ambiente, guard, state

ENV = "MARQUE_ORIGEM"
REMOTE = "remoto"

OK, FAIL, USAGE, WAITING, BLOCKED, BUSY, NO_RESULT = 0, 1, 2, 3, 4, 5, 6

MAX_REQUEST = 500        # caracteres do pedido
MAX_REQUEST_BYTES = 1024  # e bytes em UTF-8 (o que vale é o menor dos dois)
MAX_OUTPUT = 1000        # caracteres da mensagem devolvida (README: o mesmo número)
TIMEOUT = 300            # segundos para o `marque texto` terminar
# Sem uso em linguagem natural; fecham a porta para entradas com cara de shell.
# "?" e "!" ficam de fora de propósito: pontuação comum e sem efeito sem shell.
FORBIDDEN = frozenset("`$;|&<>(){}*\\")
RESULTS = {OK: "ok", FAIL: "erro", WAITING: "aguardando", BLOCKED: "bloqueado", BUSY: "ocupado",
           NO_RESULT: "sem_resultado"}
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
        if len(rest) > MAX_REQUEST or len(rest.encode("utf-8", "replace")) > MAX_REQUEST_BYTES:
            raise Refused(f"pedido longo demais (máximo {MAX_REQUEST} caracteres e {MAX_REQUEST_BYTES} bytes)")
        if FORBIDDEN & set(rest):
            raise Refused("o pedido tem caractere de shell não aceito ( ` $ ; | & < > ( ) { } * \\ )")
        return "texto", rest
    raise Refused("comando não permitido; use: texto <pedido> | status")


def view(data):
    """Recorte seguro do estado: fase, mensagem e ações com risco e motivo.
    Aceita qualquer coisa que esteja no state.json (corrompido, tipos errados)."""
    data = data if isinstance(data, dict) else {}
    raw = data.get("acoes")
    actions = [{"descricao": str(a.get("descricao", "")), "risco": str(a.get("risco", "")),
                "motivo": str(a.get("motivo", ""))} for a in (raw if isinstance(raw, list) else [])
               if isinstance(a, dict)]
    risks = [a["risco"] for a in actions]
    known = [r for r in risks if r in (guard.LOW, guard.MEDIUM, guard.HIGH, guard.BLOCKED)]
    worst = guard.worst(known)
    reason = next((a["motivo"] for a in actions if a["risco"] == worst and worst != guard.LOW), "")
    return {"fase": str(data.get("fase") or state.IDLE), "mensagem": str(data.get("mensagem") or "")[:MAX_OUTPUT],
            "acoes": actions, "riscos": risks, "motivo": reason}


def _payload(code, result, data=None, **extra):
    body = {"ok": code == OK, "codigo": code, "resultado": result}
    body.update(view(data) if data is not None else {})
    body.update(extra)
    return code, body


def _run_text(request, marque_bin, runner, timeout):
    """Roda `marque texto` no modo remoto. O código de saída do filho é a decisão:
    nenhum pré-check de estado (seria uma janela entre checar e agir)."""
    argv = [sys.executable, "-I", str(marque_bin), "texto", request]  # lista: nunca passa por shell
    env = ambiente.child_env()
    env[ENV] = REMOTE  # sempre por último
    try:
        proc = runner(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        local = {k: v for k, v in env.items() if k != ENV}  # limpeza do próprio pedido: não é remota
        runner([sys.executable, "-I", str(marque_bin), "cancelar"], env=local, stdin=subprocess.DEVNULL,
               capture_output=True, text=True, timeout=30, check=False)
        return _payload(NO_RESULT, "tempo_esgotado", state.read(), erro=f"sem resposta em {timeout}s; pedido cancelado")
    except OSError as exc:
        return _payload(FAIL, "erro", erro=f"não consegui rodar o marque: {type(exc).__name__}")
    code = proc.returncode
    if code not in RESULTS:  # 2 (uso) ou qualquer outro valor inesperado do filho
        return _payload(FAIL, "erro", erro=(proc.stderr or "").strip()[-300:] or f"marque saiu com {code}")
    extra = {}
    if code == BUSY:
        extra["erro"] = "já há um pedido em andamento; nada foi perdido, tente depois"
    elif code == NO_RESULT:
        extra["erro"] = "recusado pelo modo remoto: o PC espera uma resposta ou confirmação sua"
    return _payload(code, RESULTS[code], state.read(), **extra)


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
