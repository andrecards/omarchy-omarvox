"""Ponte para o OpenBot: `marque openbot "<tarefa>"` envia a tarefa a um webhook.

A URL e o segredo de assinatura ficam num arquivo próprio
(`~/.config/marque/openbot.env`, ou o caminho em MARQUE_OPENBOT_ENV), com:

    OPENBOT_WEBHOOK_URL=https://...
    OPENBOT_WEBHOOK_SECRET=...

O arquivo é recusado (falha fechada) se for link simbólico (ele ou a pasta), não for do
seu usuário, tiver mais de um link físico, permissão além de 0600, ou estiver dentro de
um repositório git. Nada é corrigido em silêncio: a mensagem traz o comando.
Nem a URL nem o segredo entram em argv, log ou mensagem de erro.

Envio: POST JSON {"type", "occurredAt", "data": {"payload": tarefa}} com
x-openbot-timestamp, x-openbot-delivery-id e x-openbot-signature, que é
"sha256=" + HMAC-SHA256 em hex de "<timestamp>.<delivery-id>.<corpo exato>".
"""

import errno
import hashlib
import hmac
import http.client
import json
import os
import secrets
import shlex
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import paths

ENV_PATH = "MARQUE_OPENBOT_ENV"
KEY_URL, KEY_SECRET = "OPENBOT_WEBHOOK_URL", "OPENBOT_WEBHOOK_SECRET"
EVENT_TYPE = "marque.task"
MAX_BODY = 65536
TIMEOUT = 10
LOOPBACK = {"127.0.0.1", "::1", "localhost"}

OK, FAIL, CONFIG = 0, 1, 2


class OpenbotError(Exception):
    """Erro para mostrar ao usuário. Nunca carrega URL, segredo ou corpo de resposta."""

    def __init__(self, message, code=FAIL):
        super().__init__(message)
        self.code = code


def env_path():
    return Path(os.environ.get(ENV_PATH) or paths.CONFIG_DIR / "openbot.env")


def _under(path, root):
    try:
        return Path(path).resolve().is_relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False


def _inside_repository(path):
    """Dentro de um repositório git: algum pai tem `.git`, ou o ambiente (GIT_DIR,
    GIT_WORK_TREE) aponta um repositório que contém o arquivo."""
    resolved = path.resolve()
    if any((parent / ".git").exists() for parent in resolved.parents):
        return True
    git_dir, work_tree = os.environ.get("GIT_DIR"), os.environ.get("GIT_WORK_TREE")
    if git_dir and _under(resolved, git_dir):
        return True
    if work_tree and _under(resolved, work_tree):
        return True
    # GIT_DIR sem GIT_WORK_TREE: a árvore de trabalho é a pasta atual.
    return bool(git_dir and not work_tree and _under(resolved, Path.cwd()))


def _fix_hint(path):
    return f"chmod 600 {shlex.quote(str(path))}"


def _read_secure(path):
    """Lê o arquivo de credenciais depois de validar tudo por descritor: a pasta é
    aberta com O_DIRECTORY|O_NOFOLLOW e o arquivo com O_NOFOLLOW relativo a ela, então
    trocar por link entre conferir e ler não funciona. Falha fechada, sem corrigir nada."""
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        raise OpenbotError("pasta do arquivo de credenciais não encontrada: crie e use chmod 700", CONFIG) from None
    except OSError as exc:
        why = "é link simbólico ou não é pasta" if exc.errno in (errno.ELOOP, errno.ENOTDIR) else type(exc).__name__
        raise OpenbotError(f"não consegui abrir a pasta do arquivo de credenciais ({why})", CONFIG) from None
    fd = None
    try:
        folder = os.fstat(dir_fd)
        if folder.st_uid != os.getuid() or folder.st_mode & 0o022:
            raise OpenbotError("a pasta do arquivo de credenciais precisa ser sua e sem escrita para outros", CONFIG)
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
        except FileNotFoundError:
            raise OpenbotError("arquivo de credenciais não encontrado: crie com chmod 600 (veja o README)", CONFIG) from None
        except OSError as exc:
            why = "não pode ser link simbólico" if exc.errno == errno.ELOOP else type(exc).__name__
            raise OpenbotError(f"não consegui abrir o arquivo de credenciais ({why})", CONFIG) from None
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OpenbotError("o arquivo de credenciais não é um arquivo comum", CONFIG)
        if info.st_uid != os.getuid():
            raise OpenbotError("o arquivo de credenciais precisa ser do seu usuário", CONFIG)
        if info.st_nlink != 1:
            raise OpenbotError("o arquivo de credenciais tem mais de um link físico (hardlink)", CONFIG)
        if info.st_mode & 0o177:
            raise OpenbotError(f"permissão do arquivo de credenciais muito aberta ({stat.S_IMODE(info.st_mode):04o}); "
                               f"corrija com: {_fix_hint(path)}", CONFIG)
        if _inside_repository(path):
            raise OpenbotError("o arquivo de credenciais não pode ficar dentro de um repositório git", CONFIG)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = None
            return handle.read(16384)
    except (OSError, UnicodeDecodeError):
        raise OpenbotError("não consegui ler o arquivo de credenciais", CONFIG) from None
    finally:
        if fd is not None:
            os.close(fd)
        os.close(dir_fd)


def parse_env(text):
    """KEY=VALUE por linha; `#` comenta; aspas simples ou duplas ao redor são tiradas.
    Nunca passa por shell. Linha malformada falha sem ser repetida na mensagem."""
    values = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if not sep or not key.isidentifier():
            raise OpenbotError(f"linha {number} do arquivo de credenciais é inválida (esperado CHAVE=valor)", CONFIG)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def load_credentials(path=None):
    values = parse_env(_read_secure(Path(path) if path else env_path()))
    url, secret = values.get(KEY_URL, ""), values.get(KEY_SECRET, "")
    if not url or not secret:
        raise OpenbotError(f"faltam {KEY_URL} e/ou {KEY_SECRET} no arquivo de credenciais", CONFIG)
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in LOOPBACK
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise OpenbotError(f"{KEY_URL} precisa ser https://", CONFIG)
    if not parts.hostname or parts.username or parts.password:
        raise OpenbotError(f"{KEY_URL} inválida (sem usuário/senha na URL)", CONFIG)
    return url, secret


def build_request(task, secret, now=None, delivery_id=None):
    """(corpo em bytes, cabeçalhos) já assinados."""
    now = time.time() if now is None else now
    body = json.dumps({"type": EVENT_TYPE,
                       "occurredAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                       "data": {"payload": task}}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_BODY:
        raise OpenbotError(f"tarefa grande demais (o limite do webhook é {MAX_BODY} bytes)", CONFIG)
    timestamp = str(int(now))
    delivery_id = delivery_id or f"marque-{secrets.token_hex(16)}"
    signed = f"{timestamp}.{delivery_id}.".encode("utf-8") + body
    signature = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return body, {"Content-Type": "application/json", "User-Agent": "marque-openbot/1",
                  "x-openbot-timestamp": timestamp, "x-openbot-delivery-id": delivery_id,
                  "x-openbot-signature": f"sha256={signature}"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Não segue redirecionamento: não reenvia a assinatura para outro endereço."""

    def redirect_request(self, *args, **kwargs):
        return None


HTTP_ERRORS = {
    400: "o OpenBot recusou o corpo (400)",
    401: "assinatura recusada (401): segredo errado ou relógio do PC fora de ±5 min",
    404: "rotina do webhook não existe mais (404)",
    413: "tarefa grande demais para o OpenBot (413)",
    503: "OpenBot ocupado (503): tente de novo depois",
}


def send(task, credentials=None, timeout=TIMEOUT):
    """Envia a tarefa. Devolve (código HTTP, delivery id); levanta OpenbotError em falha."""
    task = (task or "").strip()
    if not task:
        raise OpenbotError("tarefa vazia", CONFIG)
    url, secret = credentials or load_credentials()
    body, headers = build_request(task, secret)
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        if status not in (200, 202):
            raise OpenbotError(HTTP_ERRORS.get(status, f"o OpenBot respondeu com erro HTTP {status}")) from None
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise OpenbotError(f"falha de rede ao falar com o OpenBot ({type(reason).__name__})") from None
    return status, headers["x-openbot-delivery-id"]


def _log(event, **data):
    """Registro de auditoria (sem URL, segredo nem texto da tarefa); nunca derruba o comando."""
    try:
        from . import pipeline
        pipeline.log(event, **data)
    except OSError:
        pass


def run(args):
    """`marque openbot "<tarefa>"`: 0 enviado, 1 falha, 2 uso ou configuração inválida."""
    task = " ".join(args).strip()
    if not task:
        print('uso: marque openbot "<tarefa>"', file=sys.stderr)
        return CONFIG
    size = len(task.encode("utf-8"))
    try:
        status, delivery = send(task)
    except OpenbotError as exc:
        _log("openbot-falhou", bytes=size, erro=str(exc))
        print(f"marque openbot: {exc}", file=sys.stderr)
        return exc.code
    _log("openbot-enviou", entrega=delivery, http=status, bytes=size)
    print("já recebido antes (duplicado)" if status == 200 else f"enviado ao OpenBot ({delivery})")
    return OK
