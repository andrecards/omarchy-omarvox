"""Confirmação de comandos: o que o usuário vê é o que roda.

O plano que espera confirmação (`pending.json`) leva o SHA-256 da lista de ações
mostrada e a hora em que foi criado. Antes de executar, `verify` confere:

* o arquivo é do usuário, comum e sem permissão para grupo/outros;
* o hash bate (plano não foi trocado depois de mostrado);
* as ações ainda passam pelo esquema da IA (`agent.validate`) e continuam iguais;
* o plano não passou de TTL segundos.

Limite honesto: o hash fica no mesmo arquivo que o plano, então só pega adulteração
parcial, acidente e troca entre mostrar e executar. Quem já escreve nesta pasta
(0700, só você) pode refazer o arquivo inteiro; essa pessoa já é você.
"""

import hashlib
import hmac
import json
import os
import stat
import time
import unicodedata

from . import agent, paths

TTL = 120          # segundos que um plano pode esperar confirmação
SHOW_LIMIT = 200   # caracteres de comando que cabem inteiros no aviso
MIN_PROOF = 8      # dígitos do hash que provam que o usuário abriu o detalhe
COMMAND_KINDS = ("comando", "terminal")


def digest(actions):
    """SHA-256 do JSON canônico (chaves ordenadas, UTF-8) da lista de ações."""
    raw = json.dumps(actions, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def command_of(action):
    """Texto do comando de uma ação de shell; None para as demais."""
    if isinstance(action, dict) and action.get("tipo") in COMMAND_KINDS and isinstance(action.get("cmd"), str):
        return action["cmd"]
    return None


def visible(text):
    """O comando literal, mas com caracteres invisíveis (controle, bidi, separadores)
    escritos como \\u{hex}, para que nada se esconda no que está sendo mostrado."""
    out = []
    for ch in text:
        if ch == "\n" or (unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp") and ch != "\x7f"):
            out.append(ch)
        else:
            out.append(f"\\u{{{ord(ch):x}}}")
    return "".join(out)


def is_long(actions):
    """Longo demais para o aviso mostrar inteiro (ou com quebra de linha): só se
    confirma depois de abrir o detalhe completo (`omarvox pendente`)."""
    commands = [c for c in map(command_of, actions) if c is not None]
    return sum(len(c) for c in commands) > SHOW_LIMIT or any("\n" in c for c in commands)


def file_ok(path=None):
    """pending.json: arquivo comum, do usuário, sem acesso para grupo/outros, sem link."""
    try:
        info = os.lstat(path or paths.PENDING_FILE)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077


def verify(pending, now=None):
    """(ações verificadas, None) ou (None, "adulterado" | "expirado")."""
    now = time.time() if now is None else now
    plan = pending.get("plano") if isinstance(pending, dict) else None
    stored = plan.get("acoes") if isinstance(plan, dict) else None
    wanted = pending.get("acoes_sha256") if isinstance(pending, dict) else None
    if not file_ok() or not isinstance(stored, list) or not stored or not isinstance(wanted, str):
        return None, "adulterado"
    if not hmac.compare_digest(digest(stored), wanted):
        return None, "adulterado"
    created = pending.get("criado")
    if isinstance(created, bool) or not isinstance(created, (int, float)) or created > now + 5:
        return None, "adulterado"
    try:  # o mesmo esquema que valida o que a IA devolve; nada fora dele executa
        clean = agent.validate({"resposta": str(plan.get("resposta") or "ok"), "acoes": stored})["acoes"]
    except agent.AgentError:
        return None, "adulterado"
    if clean != stored:
        return None, "adulterado"
    if now - created > TTL:
        return None, "expirado"
    return clean, None


def proof_ok(pending, proof):
    """O prefixo do hash que `omarvox pendente` mostra (prova de que leu o detalhe)."""
    wanted = str(pending.get("acoes_sha256", ""))
    proof = str(proof or "").strip().lower()
    return len(proof) >= MIN_PROOF and hmac.compare_digest(wanted[:len(proof)], proof)


def new_pending(plan, heard, origin="voz", now=None):
    return {"tipo": "confirmar", "plano": plan, "ouvido": heard, "origem": origin,
            "criado": time.time() if now is None else now, "acoes_sha256": digest(plan["acoes"])}


def detail(pending, now=None):
    """Tudo o que `omarvox pendente` mostra: comandos inteiros, hash, validade."""
    now = time.time() if now is None else now
    actions, problem = verify(pending, now) if pending else (None, "nenhum")
    shown = (pending or {}).get("plano", {}).get("acoes", []) if isinstance((pending or {}).get("plano"), dict) else []
    items = []
    for action in shown if isinstance(shown, list) else []:
        cmd = command_of(action)
        items.append({"tipo": action.get("tipo") if isinstance(action, dict) else None,
                      "comando": visible(cmd) if cmd is not None else None,
                      "tamanho": len(cmd) if cmd is not None else None})
    created = (pending or {}).get("criado")
    left = round(TTL - (now - created)) if isinstance(created, (int, float)) and not isinstance(created, bool) else None
    return {"pendente": bool(pending and pending.get("tipo") == "confirmar"), "valido": actions is not None,
            "problema": problem, "expira_em_s": left, "sha256": (pending or {}).get("acoes_sha256"),
            "acoes": items}
