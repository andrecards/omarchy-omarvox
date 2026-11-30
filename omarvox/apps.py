"""Encontra o aplicativo instalado pelo nome falado.

Lê as entradas .desktop visíveis (as mesmas que o lançador mostra). Abrir um
app só é possível por uma entrada dessas, então nem a IA nem a transcrição
conseguem transformar "abrir X" em um comando arbitrário.
"""

import configparser
import difflib
import os
from pathlib import Path

from .text import normalize

# Nomes comuns em português para os lançadores do próprio Omarchy.
ALIASES = {
    "terminal": ["omarchy-launch-terminal"],
    "o terminal": ["omarchy-launch-terminal"],
    "navegador": ["omarchy-launch-browser"],
    "browser": ["omarchy-launch-browser"],
    "internet": ["omarchy-launch-browser"],
    "arquivos": ["omarchy-launch-files"],
    "gerenciador de arquivos": ["omarchy-launch-files"],
    "pastas": ["omarchy-launch-files"],
    "editor": ["omarchy-launch-editor"],
    "editor de texto": ["omarchy-launch-editor"],
}

_ARTICLES = ("o ", "a ", "os ", "as ", "aplicativo ", "app ", "programa ", "o aplicativo ", "o app ", "o programa ")


def _data_dirs():
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [home] + [Path(p) for p in system.split(":") if p]


def load_entries():
    """{desktop_id: {"nome": str, "chaves": [nomes normalizados]}}"""
    entries = {}
    for base in _data_dirs():
        folder = base / "applications"
        if not folder.is_dir():
            continue
        for file in sorted(folder.rglob("*.desktop")):
            desktop_id = str(file.relative_to(folder)).replace("/", "-")
            if desktop_id in entries:
                continue  # a primeira pasta (do usuário) vence
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                parser.read(file, encoding="utf-8")
                entry = parser["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if entry.get("Type") != "Application":
                continue
            if entry.get("NoDisplay", "").lower() == "true" or entry.get("Hidden", "").lower() == "true":
                entries[desktop_id] = None
                continue
            name = (entry.get("Name[pt_BR]") or entry.get("Name", "")).strip()
            if not name:
                continue
            keys = {normalize(name)}
            for extra in ("Name[pt_BR]", "Name[pt]", "GenericName[pt_BR]"):
                if entry.get(extra):
                    keys.add(normalize(entry[extra]))
            stem = desktop_id.removesuffix(".desktop").split(".")[-1]
            keys.add(normalize(stem.replace("-", " ")))
            # Classe da janela no Hyprland, para fechar o app pelo nome.
            wm_class = (entry.get("StartupWMClass") or desktop_id.removesuffix(".desktop")).strip()
            entries[desktop_id] = {"nome": name, "chaves": sorted(k for k in keys if k), "classe": wm_class}
    return {k: v for k, v in entries.items() if v}


def clean_query(value):
    query = normalize(value)
    changed = True
    while changed:
        changed = False
        for article in _ARTICLES:
            if query.startswith(article):
                query = query[len(article):]
                changed = True
    return query.strip()


def resolve(spoken, entries=None):
    """Devolve {"nome", "argv"} para lançar o app, ou None se não achar."""
    query = clean_query(spoken)
    if not query:
        return None
    if query in ALIASES:
        return {"nome": query, "argv": ALIASES[query]}
    entries = load_entries() if entries is None else entries
    index = {}
    for desktop_id, entry in entries.items():
        for key in entry["chaves"]:
            index.setdefault(key, (desktop_id, entry["nome"]))

    match = index.get(query)
    if not match and len(query) >= 3:
        starts = sorted(k for k in index if k.startswith(query + " ") or k == query)
        if starts:
            match = index[starts[0]]
    if not match:
        close = difflib.get_close_matches(query, list(index), n=1, cutoff=0.78)
        if close:
            match = index[close[0]]
    if not match:
        return None
    desktop_id, name = match
    return {"nome": name, "argv": ["uwsm-app", "--", desktop_id],
            "classe": entries[desktop_id].get("classe", "")}


def find_windows(spoken, clients, entries=None):
    """Endereços das janelas abertas do app falado ("calculadora" -> omacalc)."""
    query = clean_query(spoken)
    if not query:
        return [], ""
    found = resolve(query, entries) if query not in ALIASES else None
    wanted = normalize(found["classe"]) if found and found.get("classe") else ""
    label = found["nome"] if found else query
    by_class, by_text = [], []
    for client in clients:
        classes = {normalize(str(client.get("class") or "")), normalize(str(client.get("initialClass") or ""))}
        if wanted and wanted in classes:
            by_class.append(client["address"])
        elif any(query in c for c in classes if c) or query in normalize(str(client.get("title") or "")):
            by_text.append(client["address"])
    return (by_class or by_text), label


def names(entries=None):
    entries = load_entries() if entries is None else entries
    return sorted({e["nome"] for e in entries.values()})
