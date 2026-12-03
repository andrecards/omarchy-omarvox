"""Confirmação de comandos: o que o usuário vê é o que roda.

O plano que espera confirmação (`pending.json`) leva um SHA-256 do JSON canônico
(chaves ordenadas, UTF-8) de TUDO o que decide a execução: tipo, origem, o que foi
ouvido, a resposta mostrada, a hora de criação (`criado`), um nonce aleatório e a
lista de ações. Antes de executar, `verify` confere:

* o hash bate (nada foi trocado depois de mostrado, nem a hora, para estender o prazo);
* as ações ainda passam pelo esquema da IA (`agent.validate`) e continuam iguais;
* o plano não passou de TTL segundos e a hora não está no futuro (além da folga SKEW).

O arquivo em si (dono, modo, link, hardlink) é conferido em `state.read_pending`,
no mesmo descritor de onde o conteúdo é lido.

Limite honesto: o hash fica no mesmo arquivo que o plano, então só pega acidente,
edição parcial e troca entre mostrar e executar. Quem já escreve nesta pasta
(0700, só você) pode refazer o arquivo inteiro, hash incluído; essa pessoa já é você.
"""

import hashlib
import hmac
import json
import math
import re
import secrets
import time
import unicodedata
from urllib.parse import urlsplit

from . import agent

TTL = 120          # segundos que um plano pode esperar confirmação
SKEW = 5           # folga de relógio: `criado` até 5 s no futuro ainda vale
SHOW_LIMIT = 200   # caracteres de comando que cabem inteiros no aviso
SHOW_ACTIONS = 8   # máximo de ações que a ilha exibe de uma vez
PREVIEW = 200      # quanto do início de um comando longo o aviso mostra
MIN_PROOF = 12     # dígitos do hash que provam que o usuário abriu o detalhe
COMMAND_KINDS = ("comando", "terminal")
_NONCE = re.compile(r"^[0-9a-f]{32}$")
# Categorias Unicode escritas como \u{hex}: controle, formato (bidi, largura zero…),
# separadores de linha/parágrafo, espaços que não são o espaço comum, uso privado,
# não atribuídos, substitutos e marcas de combinação.
_ESCAPED = frozenset({"Cc", "Cf", "Zl", "Zp", "Zs", "Co", "Cn", "Cs", "Mn", "Me"})


def digest(core):
    """SHA-256 do JSON canônico (chaves ordenadas, UTF-8)."""
    raw = json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _core(pending):
    """O que o hash cobre, lido do próprio pending (None se faltar algo)."""
    plan = pending.get("plano")
    if not isinstance(plan, dict):
        return None
    return {"tipo": pending.get("tipo"), "origem": pending.get("origem"), "ouvido": pending.get("ouvido"),
            "resposta": plan.get("resposta"), "criado": pending.get("criado"),
            "nonce": pending.get("nonce"), "acoes": plan.get("acoes")}


def new_pending(plan, heard, origin="voz", now=None):
    """Pending de confirmação. `origin`: "voz" (fala) ou "texto" (`omarvox texto`)."""
    pending = {"tipo": "confirmar", "plano": plan, "ouvido": heard, "origem": origin,
               "criado": time.time() if now is None else now, "nonce": secrets.token_hex(16)}
    pending["sha256"] = digest(_core(pending))
    return pending


def command_of(action):
    """Texto do comando de uma ação de shell; None para as demais."""
    if isinstance(action, dict) and action.get("tipo") in COMMAND_KINDS and isinstance(action.get("cmd"), str):
        return action["cmd"]
    return None


def visible(text):
    """O comando literal, mas com o que se esconde no olho (controle, bidi, largura
    zero, espaços incomuns, marcas de combinação…) escrito como \\u{hex}. Letras
    acentuadas comuns (é, ç) passam como estão."""
    return "".join(ch if ch in "\n " or unicodedata.category(ch) not in _ESCAPED else f"\\u{{{ord(ch):x}}}"
                   for ch in text)


def non_ascii(text):
    """Caracteres não ASCII do texto (sem repetir), com o nome Unicode."""
    seen = {}
    for ch in text:
        if ord(ch) > 127 and ch not in seen:
            seen[ch] = f"U+{ord(ch):04X} {unicodedata.name(ch, 'sem nome')}"
    return list(seen.values())


def preview(text):
    """Início seguro de um comando longo. O corte é feito no texto ORIGINAL e só
    depois escapado, então nunca parte um \\u{..} ao meio. Devolve também quantas
    linhas ficam INTEIRAS de fora (a linha em que o corte cai conta como mostrada)."""
    head, tail = text[:PREVIEW], text[PREVIEW:]
    hidden = tail.count("\n") + (1 if tail and head.endswith("\n") else 0)
    return {"inicio": visible(head), "tamanho": len(text), "linhas_ocultas": hidden}


def hidden_actions_count(actions):
    """Quantas ações do plano ficam de fora do limite exibido na ilha."""
    return max(0, len(actions) - SHOW_ACTIONS)


def has_hidden_actions(actions):
    """True se alguma ação do plano ficar oculta fora do slice exibido na ilha."""
    return hidden_actions_count(actions) > 0


def is_long(actions):
    """Longo demais para o aviso mostrar inteiro (muitos caracteres, quebra de linha ou
    mais ações do que a ilha exibe): só se confirma depois de abrir `omarvox pendente`."""
    commands = [c for c in map(command_of, actions) if c is not None]
    return (has_hidden_actions(actions)
            or sum(len(c) for c in commands) > SHOW_LIMIT
            or any("\n" in c for c in commands))


def overlay_allowed(actions):
    """True somente quando o plano inteiro cabe sem omissão nem truncamento na ilha."""
    return bool(actions) and not is_long(actions)


def total_size(actions):
    return sum(len(c) for c in map(command_of, actions) if c is not None)


def code_of(pending):
    """Código curto (prefixo do hash) que o aviso mostra e `confirmar --hash` aceita."""
    return str((pending or {}).get("sha256", ""))[:MIN_PROOF]


def host_of(url):
    """Host de uma URL em forma ASCII (IDN vira punycode, para não enganar o olho)."""
    try:
        host = urlsplit(str(url)).hostname or ""
    except ValueError:
        return ""
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def verify(pending, now=None):
    """(ações verificadas, None) ou (None, "adulterado" | "expirado")."""
    now = time.time() if now is None else now
    core = _core(pending) if isinstance(pending, dict) else None
    stored = core["acoes"] if core else None
    wanted = pending.get("sha256") if core else None
    if (core is None or core["tipo"] != "confirmar" or not isinstance(stored, list) or not stored
            or not isinstance(wanted, str) or not isinstance(core["nonce"], str) or not _NONCE.match(core["nonce"])
            or not isinstance(core["ouvido"], str) or not isinstance(core["origem"], str)):
        return None, "adulterado"
    created = core["criado"]
    if isinstance(created, bool) or not isinstance(created, (int, float)) or not math.isfinite(created):
        return None, "adulterado"
    if not hmac.compare_digest(digest(core), wanted):
        return None, "adulterado"
    if created > now + SKEW:
        return None, "adulterado"
    try:  # o mesmo esquema que valida o que a IA devolve; nada fora dele executa
        clean = agent.validate({"resposta": str(core["resposta"] or "ok"), "acoes": stored})["acoes"]
    except agent.AgentError:
        return None, "adulterado"
    if clean != stored:
        return None, "adulterado"
    if now - created > TTL:
        return None, "expirado"
    return clean, None


def proof_ok(pending, proof):
    """O prefixo do hash que `omarvox pendente` mostra (prova de que leu o detalhe)."""
    wanted = str((pending or {}).get("sha256", ""))
    proof = str(proof or "").strip().lower()
    return len(proof) >= MIN_PROOF and hmac.compare_digest(wanted[:len(proof)], proof)


def detail(pending, status="ok", now=None):
    """Tudo o que `omarvox pendente` mostra: comandos inteiros, hash, validade."""
    now = time.time() if now is None else now
    if status == "ausente" or not isinstance(pending, dict) or pending.get("tipo") != "confirmar":
        problem = None if status in ("ausente", "ok") else "adulterado"
        return {"pendente": False, "valido": False, "problema": problem, "acoes": []}
    actions, problem = verify(pending, now)
    plan = pending.get("plano") if isinstance(pending.get("plano"), dict) else {}
    shown = plan.get("acoes") if isinstance(plan.get("acoes"), list) else []
    items = []
    for action in shown:
        cmd = command_of(action)
        items.append({"tipo": action.get("tipo") if isinstance(action, dict) else None,
                      "comando": visible(cmd) if cmd is not None else None,
                      "tamanho": len(cmd) if cmd is not None else None,
                      "nao_ascii": non_ascii(cmd) if cmd is not None else []})
    created = pending.get("criado")
    ok_time = isinstance(created, (int, float)) and not isinstance(created, bool) and math.isfinite(created)
    return {"pendente": True, "valido": actions is not None, "problema": problem, "origem": pending.get("origem"),
            "expira_em_s": round(TTL - (now - created)) if ok_time else None,
            "sha256": pending.get("sha256"), "codigo": code_of(pending), "acoes": items}
