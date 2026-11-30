"""Ambiente mínimo e validado para o processo filho da entrada remota.

Nada aqui importa outros módulos do Marque, para poder rodar antes deles.
O filho NÃO herda o ambiente de quem chamou: só o que está na lista abaixo,
com valor conferido, e um PATH fixo. LD_*, PYTHON*, BASH_ENV, ENV, IFS, GIT_*
e o resto ficam de fora.
"""

import os
import pwd
import re
import stat
from pathlib import Path

_SAFE_WORD = re.compile(r"^[A-Za-z0-9._@:-]{1,128}$")
_SYSTEM_PATH = ("/usr/local/bin", "/usr/bin", "/bin")


def runtime_dir_ok(path):
    """Pasta de runtime só vale se for do uid atual, modo 0700, e não for link."""
    try:
        info = os.lstat(path)
    except (OSError, TypeError, ValueError):
        return False
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700)


def runtime_dir(environ=None):
    """XDG_RUNTIME_DIR válido (do ambiente ou /run/user/<uid>) ou None."""
    environ = os.environ if environ is None else environ
    candidate = environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return candidate if os.path.isabs(candidate) and runtime_dir_ok(candidate) else None


def bus_address(runtime, environ=None):
    """Endereço do barramento de sessão se o socket estiver DENTRO do runtime validado."""
    environ = os.environ if environ is None else environ
    address = environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={runtime}/bus"
    match = re.fullmatch(r"unix:path=([^,;\s]+)(?:,[A-Za-z0-9=_.,-]*)?", address)
    if not match:
        return None
    try:
        sock = os.path.realpath(match.group(1))
        root = os.path.realpath(runtime)
        inside = os.path.commonpath([sock, root]) == root and sock != root
        return f"unix:path={match.group(1)}" if inside and stat.S_ISSOCK(os.stat(sock).st_mode) else None
    except (OSError, ValueError):
        return None


def sanitize_current():
    """Para o processo do marque-remoto, antes de importar o resto: se o runtime
    do ambiente é inválido, esquece-o (o Marque cai no /run/user/<uid>)."""
    current = os.environ.get("XDG_RUNTIME_DIR")
    if current and not (os.path.isabs(current) and runtime_dir_ok(current)):
        del os.environ["XDG_RUNTIME_DIR"]
        os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)


def child_env(environ=None):
    """Dicionário de ambiente do filho (sem MARQUE_ORIGEM; quem chama a define por último)."""
    environ = os.environ if environ is None else environ
    entry = pwd.getpwuid(os.getuid())
    home = entry.pw_dir
    env = {"HOME": home, "USER": entry.pw_name, "LOGNAME": entry.pw_name}
    for key, value in environ.items():
        if (key == "LANG" or key.startswith("LC_")) and _SAFE_WORD.match(value or ""):
            env[key] = value
    for key in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"):
        if _SAFE_WORD.match(environ.get(key) or ""):
            env[key] = environ[key]
    runtime = runtime_dir(environ)
    if runtime:
        env["XDG_RUNTIME_DIR"] = runtime
        bus = bus_address(runtime, environ)
        if bus:
            env["DBUS_SESSION_BUS_ADDRESS"] = bus
    own = [str(Path(home) / ".local/share/omarchy/bin"), str(Path(home) / ".local/bin")]
    env["PATH"] = ":".join([d for d in own if os.path.isdir(d)] + list(_SYSTEM_PATH))
    return env
