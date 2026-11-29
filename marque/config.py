"""Configuração do usuário em ~/.config/marque/config.json.

Só o que muda o comportamento fica aqui: o provedor de IA, o modelo de cada
um, o servidor local e regras extras da barreira. Tudo tem padrão; o arquivo é
opcional (`marque config` cria um com os padrões e abre no editor).
"""

import json

from . import paths

# Ordem de exibição. "local" é qualquer servidor compatível com OpenAI.
PROVIDERS = ("claude", "antigravity", "codex", "gemini", "opencode", "omp", "pi", "local")
BINARIES = {"claude": "claude", "antigravity": "agy", "codex": "codex", "gemini": "gemini",
            "opencode": "opencode", "omp": "omp", "pi": "pi"}
LABELS = {"claude": "Claude", "antigravity": "Antigravity", "codex": "Codex", "gemini": "Gemini",
          "opencode": "OpenCode", "omp": "Oh My Pi", "pi": "Pi"}


def label(provider):
    """Nome de exibição; "local" segue o idioma do sistema."""
    if provider == "local":
        from .i18n import t
        return t("local_model")
    return LABELS.get(provider, provider)

DEFAULTS = {
    "provedor": "claude",
    # Nomes para chamar por voz ("Omarchy, abra o terminal"). O primeiro aparece no painel.
    "nomes": ["Omarchy", "Archy"],
    # Provedores escondidos do painel e da troca automática.
    "ocultos": [],
    # Modelo por provedor; vazio usa o padrão da própria CLI. Os padrões são
    # os mais rápidos, porque comando de voz pede resposta em segundos.
    "modelos": {"claude": "haiku", "antigravity": "gemini-3.8-flash-low", "codex": "",
                "gemini": "", "opencode": "", "omp": "", "pi": "", "local": ""},
    # Servidor local: vazio procura sozinho nas portas do ollama (11434),
    # llama.cpp (8080), LM Studio (1234) e afins.
    "local": {"url": "", "modelo": ""},
    # Idioma da transcrição; vazio segue o idioma do Omarchy.
    "idioma": "",
    # Microfone (nome do nó do PipeWire, veja `wpctl status`); vazio = o padrão.
    "microfone": "",
    "tempo_limite_ia": 90,
    # Regras suas que a IA deve seguir (texto livre, em qualquer idioma).
    "instrucoes_extras": "",
    # Regex extras: "bloquear" recusa sempre, "confirmar" pede confirmação.
    "barreira": {"bloquear": [], "confirmar": []},
}


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        user = json.loads(paths.CONFIG_FILE.read_text())
    except (OSError, ValueError):
        user = {}
    if isinstance(user, dict):
        for key, value in user.items():
            if isinstance(cfg.get(key), dict) and isinstance(value, dict):
                cfg[key].update(value)
            elif key in cfg:
                cfg[key] = value
    if not isinstance(cfg["nomes"], list) or not all(isinstance(n, str) and n.strip() for n in cfg["nomes"]):
        cfg["nomes"] = list(DEFAULTS["nomes"])
    if cfg["provedor"] not in PROVIDERS:
        cfg["provedor"] = DEFAULTS["provedor"]
    return cfg


def _write(data):
    paths.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = paths.CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(paths.CONFIG_FILE)


def _user_data():
    try:
        data = json.loads(paths.CONFIG_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_provider(name):
    if name not in PROVIDERS:
        raise ValueError(f"provedor desconhecido: {name}")
    data = _user_data()
    data["provedor"] = name
    _write(data)


def save(key, value):
    """Grava uma chave de primeiro nível (ou "modelos.<provedor>")."""
    data = _user_data()
    if "." in key:
        group, sub = key.split(".", 1)
        merged = load()[group]
        merged.update(data.get(group) or {})
        merged[sub] = value
        data[group] = merged
    else:
        data[key] = value
    _write(data)


def ensure_file():
    """Deixa o config.json completo: as chaves que faltam ganham o padrão e o
    que o usuário já escolheu fica como está. Assim o arquivo aberto em
    `marque config` sempre mostra todas as opções."""
    current = _user_data()
    merged = load()
    if current != merged:
        _write(merged)
    return paths.CONFIG_FILE
