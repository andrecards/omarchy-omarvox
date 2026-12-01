"""Obvious commands resolved on the spot, without AI (Portuguese and English).

Each rule returns a plan in the same shape the AI returns. `sistema` actions
carry a fixed argv built here; they never pass free text to a shell.
"""

import json
import re
import subprocess
import time
import urllib.parse

from . import apps
from .i18n import t as tr
from .text import normalize, parse_number

_OPEN = (r"(?:abr[ae]|abrir|abre|inici[ae]|iniciar|lanc[ae]|execut[ae]|rod[ae]|mostr[ae]"
         r"|open|launch|start|run|show)")
_CLOSE = r"(?:fech[ae]|fechar|encerr[ae]|encerrar|sai[ar]? d[oa]|close|quit|exit|kill)"
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|br|org|net|io|dev|app|gov|edu)(\.br)?(/\S*)?$")
_TO = r"(?:em|para|pra|a|to|at)"


def _sys(descricao, *argv):
    return {"tipo": "sistema", "descricao": descricao, "argv": list(argv)}


def _plan(resposta, *acoes):
    return {"resposta": resposta, "pergunta": None, "acoes": list(acoes)}


def _search(query, site):
    query = query.strip()
    if site == "youtube":
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    else:
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
    return _plan(tr("searching", query=query), {"tipo": "abrir_url", "url": url})


def _volume(t):
    if "volume" not in t and not re.match(r"^(silenci[ae]|mudo|mute|unmute|tire o som|tira o som|desmut[ae]|mut[ae])\b", t):
        return None
    m = re.search(rf"\bvolume\b.*?\b{_TO}\s+(.+)$", t)
    if m:
        value = parse_number(m.group(1))
        if value is not None and 0 <= value <= 150:
            msg = tr("volume_at", value=value)
            return _plan(msg, _sys(msg, "wpctl", "set-volume", "-l", "1.5", "@DEFAULT_AUDIO_SINK@", f"{value}%"))
    if re.search(r"\b(aument[ae]|sob[ea]|suba|mais alto|turn up|raise|increase)\b.*\bvolume\b|\bvolume\b.*\b(mais alto|pra cima|up)\b", t):
        return _plan(tr("volume_up"), _sys(tr("volume_up"), "omarchy-audio-output-volume", "raise"))
    if re.search(r"\b(abaix[ae]|diminu[ai]|baix[ae]|reduz[ae]?|turn down|lower|decrease)\b.*\bvolume\b|\bvolume\b.*\b(mais baixo|pra baixo|down)\b", t):
        return _plan(tr("volume_down"), _sys(tr("volume_down"), "omarchy-audio-output-volume", "lower"))
    if re.search(r"^(silenci[ae]|mudo|mute|unmute|tire o som|tira o som|desmut[ae]|mut[ae])\b|\b(deixe|coloque|bote) (no|em) mudo\b", t):
        return _plan(tr("mute"), _sys(tr("mute"), "omarchy-audio-output-volume", "mute-toggle"))
    return None


def _brightness(t):
    if "brilho" not in t and "brightness" not in t:
        return None
    m = re.search(rf"\b(?:brilho|brightness)\b.*?\b{_TO}\s+(.+)$", t)
    if m:
        value = parse_number(m.group(1))
        if value is not None and 1 <= value <= 100:
            msg = tr("brightness_at", value=value)
            return _plan(msg, _sys(msg, "omarchy-brightness-display", f"{value}%"))
    if re.search(r"\b(aument[ae]|sob[ea]|suba|mais|up|raise|increase)\b", t):
        return _plan(tr("brightness_up"), _sys(tr("brightness_up"), "omarchy-brightness-display", "+10%"))
    if re.search(r"\b(abaix[ae]|diminu[ai]|baix[ae]|reduz[ae]?|menos|down|lower|decrease|dim)\b", t):
        return _plan(tr("brightness_down"), _sys(tr("brightness_down"), "omarchy-brightness-display", "10%-"))
    return None


def _window(t):
    if re.search(r"^(fech[ae]|fechar|close)\s+(a |essa |esta |the |this )?(janela|window)$", t):
        return _plan(tr("close_window"), _sys(tr("close_window"), "hyprctl", "dispatch", "hl.dsp.window.close()"))
    if re.search(r"\b(tela cheia|fullscreen|full screen)\b", t):
        return _plan(tr("fullscreen"), _sys(tr("fullscreen"), "hyprctl", "dispatch",
                                            'hl.dsp.window.fullscreen({ mode = "fullscreen" })'))
    if re.search(r"^(trav[ae]|bloqueie|bloquear|travar|lock)\s+(a |o |the )?(tela|computador|pc|screen|computer)$", t):
        return _plan(tr("lock"), _sys(tr("lock"), "omarchy-system-lock"))
    if re.search(r"\b(tir[ae]|faz|faca|take)\s+(um |uma |a )?(print|captura de tela|screenshot)\b", t):
        return _plan(tr("screenshot"), _sys(tr("screenshot"), "omarchy-capture-screenshot"))
    return None


def hypr_clients():
    try:
        out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=3).stdout
        data = json.loads(out)
        return data if isinstance(data, list) else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _close_app(t, entries, clients):
    m = re.match(rf"^{_CLOSE}\s+(?:o |a |the )?(?:aplicativo |app |programa |janelas? d[oa] )?(.+)$", t)
    if not m or m.group(1) in ("janela", "essa janela", "esta janela", "window", "this window"):
        return None
    clients = hypr_clients() if clients is None else clients
    addresses, label = apps.find_windows(m.group(1), clients, entries)
    if not addresses:
        return None  # a IA decide (ou explica que não está aberto)
    msg = tr("closing", name=label)
    actions = [_sys(msg, "hyprctl", "dispatch", f'hl.dsp.window.close({{ window = "address:{a}" }})')
               for a in addresses[:5]]
    return _plan(msg, *actions)


def _clock(t):
    if re.search(r"^(que horas sao|que hora e|me diga as horas|what time is it|what's the time|whats the time)$", t):
        return _plan(tr("time_now", time=time.strftime("%H:%M")))
    if re.search(r"^(que dia e hoje|qual a data de hoje|que data e hoje|what day is it|what's the date|whats the date|what is the date)$", t):
        return _plan(tr("date_today", date=time.strftime("%d/%m/%Y")))
    return None


def _open(t, entries):
    m = re.match(rf"^{_OPEN}\s+(?:o |a |the )?(?:site\s+(?:do |da |de )?|website )?(.+)$", t)
    if not m:
        return None
    target = m.group(1).strip()
    domain = re.sub(r" (ponto|dot) ", ".", target).replace(" ", "")
    if _DOMAIN.match(domain):
        return _plan(tr("opening", name=domain), {"tipo": "abrir_url", "url": "https://" + domain})
    found = apps.resolve(target, entries)
    if found:
        return _plan(tr("opening", name=found["nome"]), {"tipo": "abrir_app", "app": target})
    return None


def match(spoken, entries=None, clients=None):
    """Plano para o comando falado, ou None para mandar à IA."""
    t = normalize(spoken)
    if not t:
        return None
    m = re.match(r"^(?:pesquis[ae]|procur[ae]|busqu[ea]|busca|search|look up|google)\s+"
                 r"(?:no |na |on )?(google|youtube|internet|the web)?\s*(?:por |sobre |for )?(.+)$", t)
    if m:
        return _search(m.group(2), m.group(1) or "google")
    for rule in (_volume, _brightness, _window, _clock):
        plan = rule(t)
        if plan:
            return plan
    if re.match(rf"^{_CLOSE}\b", t):
        return _close_app(t, entries, clients)
    return _open(t, entries)


_CANCEL = re.compile(r"^(cancel[ae]?|cancelar|esquec[ae]|deixa pra la|nada|para|pare|nao precisa"
                     r"|never ?mind|forget it|stop|nothing)$")
# A frase INTEIRA tem de ser um "sim" ou um "não" (a pontuação do fim é ignorada).
# "sim, mas primeiro apague tudo" não confirma e "não sei" não cancela: viram pedido novo.
_YES = re.compile(r"^(sim|pode|pode sim|sim pode|sim por favor|confirmo|confirma|confirmar|ok|okay|beleza"
                  r"|manda ver|faca|faz|vai|claro|claro que sim"
                  r"|yes|yeah|yep|sure|do it|go ahead|yes go ahead|yes please|confirm)$")
_NO = re.compile(r"^(nao|negativo|cancel[ae]?|cancelar|para|pare|deixa|deixa pra la|nao obrigado|nao pode"
                 r"|no|nope|no thanks|don't|dont|stop)$")


def is_cancel(spoken):
    return bool(_CANCEL.match(normalize(spoken)))


def yes_or_no(spoken):
    """True (sim), False (não) ou None (qualquer outra frase: assunto novo)."""
    t = re.sub(r"\.\s+", " ", normalize(spoken))
    if _NO.match(t):
        return False
    if _YES.match(t):
        return True
    return None
