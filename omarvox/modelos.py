"""Catálogo de modelos de cada provedor, para escolher no painel.

Lido das próprias CLIs quando possível (agy models, opencode models, servidor
local) e guardado em ~/.local/state/omarvox/modelos.json; atualizado quando os
provedores são testados. Vazio na escolha = o padrão da CLI.
"""

import json
import subprocess

from . import agent, config, paths

CATALOG_FILE = paths.STATE_DIR / "modelos.json"
MAX_PER_PROVIDER = 40

# Aliases estáveis do Claude Code (sempre o modelo mais novo de cada família).
CLAUDE = ["haiku", "sonnet", "opus", "fable"]


def _lines(argv, timeout=30):
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def discover(provider):
    if provider == "claude":
        return list(CLAUDE)
    if provider == "antigravity":
        # "id<TAB>Nome" depois de uma linha "Fetching…"
        return [line.split("\t")[0] for line in _lines(["agy", "models"]) if "\t" in line]
    if provider == "opencode":
        return [line for line in _lines(["opencode", "models"]) if "/" in line and " " not in line]
    if provider == "local":
        found = agent.local_endpoint(config.load().get("local"))
        if not found:
            return []
        try:
            data = agent._http_json(found[0] + "/models", timeout=2).get("data") or []
        except (OSError, ValueError, AttributeError):
            return []
        return [str(m.get("id")) for m in data if m.get("id")]
    return []  # codex, gemini, omp, pi: sem lista confiável; fica o padrão da CLI


def refresh():
    catalog = {provider: discover(provider)[:MAX_PER_PROVIDER] for provider in agent.available()}
    paths.ensure_dirs()
    CATALOG_FILE.write_text(json.dumps(catalog, ensure_ascii=False, indent=2))
    return catalog


def load():
    try:
        data = json.loads(CATALOG_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}
