"""Executa as ações já aprovadas pela barreira."""

import os
import shlex
import subprocess

from . import apps
from .i18n import t as tr


class ExecError(Exception):
    pass


# Marca os filhos: um comando rodado pelo Omarvox não confirma nem manda pedidos
# ao próprio Omarvox (veja bin/omarvox). Defesa em profundidade, não fronteira:
# quem limpa o ambiente a contorna, e é por isso que o comando foi confirmado antes.
CHILD_MARK = "OMARVOX_EXECUTANDO"


def _env():
    return {**os.environ, CHILD_MARK: "1"}


def _spawn(argv, env=None):
    """Lança desacoplado: o app continua vivo depois que o Omarvox sai."""
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, env=env)


def describe(action):
    kind = action["tipo"]
    if kind == "abrir_app":
        return tr("open_x", target=action["app"])
    if kind == "abrir_url":
        return tr("open_x", target=action["url"])
    if kind == "sistema":
        return action["descricao"]
    return action.get("descricao") or action["cmd"]


def run(action, timeout=60):
    """Executa uma ação e devolve um texto curto de resultado (pode ser vazio)."""
    kind = action["tipo"]
    if kind == "abrir_app":
        found = apps.resolve(action["app"])
        if not found:
            raise ExecError(tr("exec_no_app", app=action["app"]))
        _spawn(found["argv"])
        return ""
    if kind == "abrir_url":
        _spawn(["uwsm-app", "--", "xdg-open", action["url"]])
        return ""
    if kind == "sistema":
        result = subprocess.run(action["argv"], capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0:
            raise ExecError((result.stderr or result.stdout).strip()[:200] or tr("exec_code", code=result.returncode))
        return ""
    if kind == "terminal":
        script = f"{action['cmd']}\necho\nread -rp {shlex.quote(tr('press_enter'))} _"
        _spawn(["uwsm-app", "--", "xdg-terminal-exec", "bash", "-lc", script], env=_env())
        return ""
    if kind == "comando":
        try:
            result = subprocess.run(["bash", "-lc", action["cmd"]], capture_output=True,
                                    text=True, timeout=timeout, stdin=subprocess.DEVNULL, env=_env())
        except subprocess.TimeoutExpired as exc:
            raise ExecError(tr("exec_timeout", seconds=timeout) + ": " + shlex.quote(action["cmd"])[:80]) from exc
        output = (result.stdout or "").strip()
        if result.returncode != 0:
            raise ExecError((result.stderr or output).strip()[-200:] or tr("exec_code", code=result.returncode))
        return output[-300:]
    raise ExecError(tr("g_unknown") + f": {kind}")
