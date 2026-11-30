"""Histórico com cadeia de hashes (SHA-256) e a verificação dela.

Cada registro do historico.jsonl leva `anterior` (o hash do registro de antes)
e `hash` (SHA-256 do próprio registro sem o campo `hash`). Editar, apagar ou
reordenar uma linha do meio quebra a cadeia e `marque auditar` aponta a linha.

Limite honesto: quem consegue escrever no arquivo também consegue refazer a
cadeia inteira, e cortar só o FIM não deixa rastro dentro do próprio arquivo.
Isto detecta adulteração acidental e parcial, não é prova contra um invasor.
Para flagrar o corte do fim, guarde fora da máquina a âncora que
`marque auditar --ancora` imprime ("<n>:<hash>") e confira depois com
`marque auditar --ancora <n>:<hash>`.
"""

import fcntl
import hashlib
import json
import os
import re

from . import paths

GENESIS = "0" * 64
_CHUNK = 8192


def digest(record):
    """Hash do registro sem o campo `hash` (JSON canônico: chaves ordenadas)."""
    body = {key: value for key, value in record.items() if key != "hash"}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _last_line(handle):
    """Última linha não vazia do arquivo, lendo de trás para frente."""
    end = handle.seek(0, os.SEEK_END)
    data, pos = b"", end
    while pos > 0:
        step = min(_CHUNK, pos)
        pos -= step
        handle.seek(pos)
        data = handle.read(step) + data
        lines = [line for line in data.split(b"\n") if line.strip()]
        if len(lines) > 1 or (lines and pos == 0):
            return lines[-1]
    return b""


def _tail_hash(handle):
    """Hash que o próximo registro deve citar; GENESIS se não há cadeia ainda."""
    try:
        record = json.loads(_last_line(handle))
    except ValueError:
        return GENESIS
    if isinstance(record, dict) and isinstance(record.get("hash"), str):
        return record["hash"]
    return GENESIS  # histórico antigo, sem cadeia


def append(record):
    """Acrescenta um registro encadeado. O flock evita dois processos
    (ouvir, motor, ponte remota) lerem o mesmo `anterior`."""
    paths.ensure_dirs()
    fd = os.open(paths.LOG_FILE, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "r+b") as handle:
        try:
            os.fchmod(handle.fileno(), 0o600)  # arquivo antigo, criado com umask aberta
        except OSError:
            pass
        fcntl.flock(handle, fcntl.LOCK_EX)
        chained = dict(record, anterior=_tail_hash(handle))
        chained["hash"] = digest(chained)
        line = json.dumps(chained, ensure_ascii=False) + "\n"
        handle.write(line.encode("utf-8"))  # O_APPEND: sempre no fim
        handle.flush()
        os.fsync(handle.fileno())
    return chained


def anchor(result):
    """Âncora "<n>:<hash>" de um resultado de verify() (n = registros encadeados)."""
    return f"{result['encadeados']}:{result['ultimo_hash'] or GENESIS}"


def verify(path=None, expected_anchor=None):
    """Confere a cadeia sem escrever nada (com flock compartilhado: espera um
    append em andamento em vez de ler uma linha pela metade).

    Devolve {"ok", "registros", "encadeados", "legados", "ultimo_hash", "ancora",
    "quebra"}, onde `quebra` é None ou {"linha", "motivo"} (a primeira falha).
    Linhas antigas sem hash só valem antes do primeiro registro encadeado.
    Com `expected_anchor` ("<n>:<hash>", de uma execução anterior) também exige
    que o registro encadeado de número n tenha aquele hash: cortar o fim ou
    reescrever o começo deixa de passar despercebido.
    """
    path = path or paths.LOG_FILE
    result = {"ok": True, "registros": 0, "encadeados": 0, "legados": 0, "ultimo_hash": None,
              "ancora": None, "quebra": None}
    previous = GENESIS
    chained = False
    wanted = None
    if expected_anchor is not None:
        count, _, digest_ = str(expected_anchor).partition(":")
        if not count.isdigit() or not re.fullmatch(r"[0-9a-f]{64}", digest_):
            raise ValueError("âncora inválida; esperado <n>:<hash de 64 hex>")
        wanted = (int(count), digest_)
    number = 0

    def fail(line, reason):
        result["ok"] = False
        result["quebra"] = {"linha": line, "motivo": reason}
        return result

    with open(path, "rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH)
        for number, raw in enumerate(handle, 1):
            if not raw.strip():
                continue
            result["registros"] += 1
            try:
                record = json.loads(raw)
            except ValueError:
                return fail(number, "linha não é JSON válido")
            if not isinstance(record, dict):
                return fail(number, "registro não é um objeto JSON")
            if "hash" not in record:
                if chained:
                    return fail(number, "registro sem hash depois do início da cadeia")
                result["legados"] += 1
                continue
            if record.get("anterior") != previous:
                return fail(number, "o hash anterior não confere (linha removida, trocada ou reordenada)")
            if record["hash"] != digest(record):
                return fail(number, "o conteúdo não bate com o hash (registro alterado)")
            chained = True
            previous = record["hash"]
            result["encadeados"] += 1
            result["ultimo_hash"] = previous
            if wanted and result["encadeados"] == wanted[0] and previous != wanted[1]:
                return fail(number, "a âncora não confere: o registro nesta posição mudou")
    result["ancora"] = anchor(result)
    if wanted and result["encadeados"] < wanted[0]:
        return fail(number, f"cadeia mais curta que a âncora ({result['encadeados']} < {wanted[0]}): o fim foi cortado")
    return result
