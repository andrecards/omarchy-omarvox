"""Barreira de segurança: classifica cada ação antes de qualquer execução.

Níveis: BAIXO executa direto, ALTO pede confirmação e BLOQUEADO nunca roda
(MEDIO existe só como resultado interno de `classify_command`, que `_classify` sobe
para ALTO; por isso o pipeline não tem mais o antigo "executa e avisa": todo comando já
foi confirmado, e `abrir_url` BAIXO aparece no próprio aviso, com o host destacado).
Um plano com qualquer ação bloqueada é recusado inteiro, porque as ações
costumam depender umas das outras.

AS REGEX NÃO SÃO UMA FRONTEIRA DE SEGURANÇA. Elas só recusam o que é óbvio
(`sudo`, `rm -rf /`…) e dão um motivo legível ao pedido de confirmação. Quem
protege é a regra de que TODO comando de shell (`comando`/`terminal`), casando
ou não com alguma regex, precisa da confirmação do usuário, mostrada com o
comando exato. Uma regex que não pega um comando (`bash -c`, `python3 -c`,
`find -delete`…) nunca dispensa a confirmação.
"""

import re
from pathlib import Path
from urllib.parse import urlsplit

from .i18n import t as tr
from .text import strip_accents

LOW, MEDIUM, HIGH, BLOCKED = "baixo", "medio", "alto", "bloqueado"
_ORDER = {LOW: 0, MEDIUM: 1, HIGH: 2, BLOCKED: 3}

# Início de um comando: começo da linha ou depois de ; & | ( ` $( ou newline.
_CMD = r"(?:^|[;&|(`\n]|\$\()\s*"
_WRITE = r"(?:>|\btee\b|\brm\b|\bmv\b|\bcp\b|\bsed\s+-i|\bchmod\b|\bchown\b|\bln\b|\binstall\b|\btruncate\b|\btouch\b|\bmkdir\b|\brmdir\b)"

_BLOCK = [
    (rf"{_CMD}(?:sudo|pkexec|doas|su|run0)\b", "g_root"),
    (r"\bmkfs|\bdd\s+[^|;&]*\bof=|\bwipefs\b|\bfdisk\b|\bparted\b|\bsfdisk\b|\bshred\b|\bblkdiscard\b", "g_disk"),
    (r":\(\)\s*\{", "g_forkbomb"),
    (rf"{_CMD}(?:pacman|yay|paru|pamac)\s+-\w*[sru]","g_packages"),
    (r"\brm\s+(?:-[a-z]+\s+)*(?:/|/\*|~|~/|~/\*|\$home|\$home/|/home|/home/[^/\s]+/?|@HOME@|@HOME@/)?\s*(?:$|[;&|])", "g_wipe_home"),
    (r"\brm\s+(?:-[a-z]+\s+)*['\"]?(?:/|~|\$home)['\"]?\s*(?:$|[;&|])", "g_wipe_home"),
    (r"\b(?:chmod|chown)\s+(?:-\w+\s+)*-r\w*\s+\S+\s+(?:/|~|@HOME@)\s*(?:$|[;&|])", "g_perms_bulk"),
    (r"(?:curl|wget)\b[^|]*\|\s*(?:ba|z|da|fi)?sh\b", "g_curl_sh"),
    (rf"{_CMD}systemctl\s+(?!--user)(?:\S+\s+)*?(?:start|stop|restart|enable|disable|mask|unmask|kill|edit|daemon-reload)\b", "g_system_service"),
    (r"(?:~|\$home|@HOME@)/\.(?:ssh|gnupg|aws|password-store)\b|\bbitwarden\b|\bkeyring\b", "g_secrets"),
    (rf"{_WRITE}[^;&|]*\s(?:/etc|/boot|/usr|/bin|/sbin|/lib|/lib64|/opt|/var|/root|/srv|/sys|/proc|/dev/(?:sd|nvme|mmc))\b", "g_system_dir"),
    (r">\s*/(?:etc|boot|usr|bin|sbin|lib|opt|var|root|sys|proc|dev/(?:sd|nvme|mmc))\b", "g_system_dir"),
    (r"\bomarchy-(?:system-factory-reset|reinstall)\w*", "g_reset"),
    # Comandos que dirigem o próprio Omarvox (confirmar, mandar pedido, mexer nos arquivos
    # de confirmação). Defesa em profundidade: reconhece as formas comuns (nome, caminho
    # real do entrypoint e interpretadores que citam `omarvox`), não ofuscação
    # (`x=omar""vox; $x confirmar`, globs). A confirmação do usuário continua obrigatória.
    (r"\bomarvox(?:\.py)?\b[^;&|\n]*\b(?:confirmar|confirm|texto|text)\b", "g_self_confirm"),
    (r"\b(?:python[\d.]*|perl|ruby|node|nodejs|lua|php|deno|bun|awk|gawk)\b[^;&|\n]*omarvox", "g_self_confirm"),
    (r"omarvox/(?:pending\.json|state\.json|pipeline\.(?:lock|pid)|agent\.pid|recorder\.pid)", "g_self_confirm"),
    (r"@SELF@[^;&|\n]*\b(?:confirmar|confirm|texto|text)\b", "g_self_confirm"),
    (r"\b(?:ln|cp|mv|rsync|install)\b[^;&|\n]*@SELF@", "g_self_confirm"),
    (r"\bomarchy-shell\s+lock\b.*\bunlock\b", "g_lock"),
]

_HIGH = [
    (r"\brm\b|\bmv\b|\bunlink\b|\brmdir\b", "g_delete"),
    (r"\b(?:shutdown|reboot|poweroff|halt|hibernate|suspend)\b|\bsystemctl\s+(?:--user\s+)?(?:poweroff|reboot|suspend|hibernate)\b", "g_power"),
    (r"\b(?:kill|pkill|killall)\b|\bhyprctl\s+(?:kill|dispatch\s+exit)\b", "g_kill"),
    (r"\bgit\s+(?:push|reset|clean|checkout\s+--|restore|rebase|commit)\b", "g_git"),
    (r"(?<![>&2])>(?!>|&)\s*(?!/dev/null\b)\S", "g_overwrite"),
    (r"\bsed\s+-i|\btruncate\b|\bchmod\b|\bchown\b|\bcrontab\b", "g_edit"),
    (r"\bsystemctl\s+--user\s+(?:stop|disable|mask|restart)\b", "g_user_service"),
    (r"\bomarchy[- ](?:update|refresh|plugin\s+(?:remove|disable)|pkg-(?:install|remove|add|drop))\w*", "g_omarchy"),
    (r"\b(?:npm|pnpm|pip|pipx|cargo|uv)\s+(?:install|uninstall|remove|add)\b|\bflatpak\s+(?:install|uninstall)\b", "g_install"),
    (r"/\.config/(?:hypr|omarchy|uwsm|systemd)\b", "g_config"),
]


_HOME = re.escape(str(Path.home()).lower())
# Caminho REAL (resolvido) de onde este código roda: pega o entrypoint pelo caminho
# absoluto e a criação de atalhos (ln/cp) que o renomeariam.
_SELF = re.escape(str(Path(__file__).resolve().parent.parent).lower())
_BLOCK = [(pattern.replace("@HOME@", _HOME).replace("@SELF@", _SELF), reason) for pattern, reason in _BLOCK]
_HIGH = [(pattern.replace("@HOME@", _HOME), reason) for pattern, reason in _HIGH]


def _match(rules, command):
    lowered = strip_accents(command.lower())
    for pattern, reason in rules:
        if re.search(pattern, lowered):
            return reason
    return None


def classify_command(command, extra=None):
    """(nível, chave do motivo) para um comando de shell."""
    extra = extra or {}
    block = _BLOCK + [(p, "g_user_block") for p in extra.get("bloquear", [])]
    reason = _match(block, command)
    if reason:
        return BLOCKED, reason
    high = _HIGH + [(p, "g_user_confirm") for p in extra.get("confirmar", [])]
    reason = _match(high, command)
    if reason:
        return HIGH, reason
    return MEDIUM, "g_command"


def classify(action, extra=None):
    """(nível, motivo traduzido) para uma ação do plano."""
    level, reason = _classify(action, extra)
    return level, tr(reason)


def _classify(action, extra=None):
    kind = action.get("tipo")
    if kind == "sistema":
        return LOW, "g_fixed"
    if kind == "abrir_app":
        return LOW, "g_app"
    if kind == "abrir_url":
        if _url_ok(str(action.get("url", ""))):
            return LOW, "g_site"
        return BLOCKED, "g_bad_url"
    if kind in ("comando", "terminal"):
        level, reason = classify_command(str(action.get("cmd", "")), extra)
        # Shell de formato livre: o que a regex não reconhece também pede confirmação.
        return (HIGH, "g_free_shell") if level == MEDIUM else (level, reason)
    return BLOCKED, "g_unknown"


def _url_ok(url):
    """http(s) com host, sem usuário/senha antes do host (`https://banco.com@evil.com`),
    sem barra invertida, aspas, controle ou espaço."""
    if not re.fullmatch(r"https?://[^\x00-\x20\x7f'\"`\\<>]+", url, re.IGNORECASE):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc
    except ValueError:
        return False


def worst(levels):
    return max(levels, key=lambda level: _ORDER[level]) if levels else LOW
