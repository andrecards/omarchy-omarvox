"""Consumo de tokens por provedor e modelo, para o medidor do painel.

Cada resposta da IA traz quanto gastou; cada provedor informa de um jeito, e
os `from_*` abaixo convertem para um formato só:

    {"entrada", "saida", "cache_leitura", "cache_escrita", "raciocinio", "custo", "modelo"}

`custo` é em US$ e só existe quando o provedor informa (o Claude informa).
`modelo` é o nome real quando o provedor diz qual modelo respondeu.

Guardado em ~/.local/state/omarvox/consumo.json: total desde o último "zerar"
e os últimos 30 dias, por provedor e modelo.
"""

import json
import time

from . import paths

FILE = paths.STATE_DIR / "consumo.json"
KEEP_DAYS = 30
FIELDS = ("entrada", "saida", "cache_leitura", "cache_escrita", "raciocinio")


def _int(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def from_claude(event):
    """Evento `result` do Claude Code (stream-json ou json)."""
    models = event.get("modelUsage") or {}
    if models:
        name, data = next(iter(models.items()))
        return {"entrada": _int(data.get("inputTokens")), "saida": _int(data.get("outputTokens")),
                "cache_leitura": _int(data.get("cacheReadInputTokens")),
                "cache_escrita": _int(data.get("cacheCreationInputTokens")),
                "raciocinio": _int(data.get("thinkingTokens")),
                "custo": float(data.get("costUSD") or event.get("total_cost_usd") or 0), "modelo": name}
    usage = event.get("usage") or {}
    return {"entrada": _int(usage.get("input_tokens")), "saida": _int(usage.get("output_tokens")),
            "cache_leitura": _int(usage.get("cache_read_input_tokens")),
            "cache_escrita": _int(usage.get("cache_creation_input_tokens")), "raciocinio": 0,
            "custo": float(event.get("total_cost_usd") or 0), "modelo": None}


def from_antigravity(result):
    """Objeto `result` do Antigravity (agy)."""
    usage = result.get("usage") or {}
    return {"entrada": _int(usage.get("input_tokens")), "saida": _int(usage.get("output_tokens")),
            "cache_leitura": _int(usage.get("cache_read_tokens")), "cache_escrita": 0,
            "raciocinio": _int(usage.get("thinking_tokens")), "custo": None, "modelo": None}


def from_opencode(data):
    """Campo `data` da rota generate do OpenCode."""
    tokens = data.get("tokens") or {}
    cache = tokens.get("cache") or {}
    cost = data.get("cost")
    return {"entrada": _int(tokens.get("input")), "saida": _int(tokens.get("output")),
            "cache_leitura": _int(cache.get("read")), "cache_escrita": _int(cache.get("write")),
            "raciocinio": _int(tokens.get("reasoning")),
            "custo": float(cost) if isinstance(cost, (int, float)) else None, "modelo": None}


def from_openai(reply):
    """Resposta de um servidor local compatível com OpenAI."""
    usage = reply.get("usage") or {}
    return {"entrada": _int(usage.get("prompt_tokens")), "saida": _int(usage.get("completion_tokens")),
            "cache_leitura": 0, "cache_escrita": 0, "raciocinio": 0, "custo": 0.0,
            "modelo": reply.get("model")}


def _empty():
    return dict({f: 0 for f in FIELDS}, pedidos=0, custo=0.0, custo_conhecido=False)


def _add(bucket, usage):
    bucket["pedidos"] = bucket.get("pedidos", 0) + 1
    for field in FIELDS:
        bucket[field] = bucket.get(field, 0) + _int(usage.get(field))
    if usage.get("custo") is not None:
        bucket["custo"] = round(bucket.get("custo", 0.0) + float(usage["custo"]), 6)
        bucket["custo_conhecido"] = True


def load():
    try:
        data = json.loads(FILE.read_text())
        if isinstance(data, dict) and isinstance(data.get("provedores"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"desde": time.strftime("%Y-%m-%d"), "provedores": {}}


def _save(data):
    paths.ensure_dirs()
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(FILE)


def record(provider, configured_model, usage):
    """Soma um pedido. `usage` None = o provedor não informou tokens (conta só o pedido)."""
    usage = usage or {}
    model = usage.get("modelo") or configured_model or "padrão"
    today = time.strftime("%Y-%m-%d")
    data = load()
    entry = data["provedores"].setdefault(provider, {}).setdefault(model, {"total": _empty(), "dias": {}})
    _add(entry["total"], usage)
    _add(entry["dias"].setdefault(today, _empty()), usage)
    for day in sorted(entry["dias"])[:-KEEP_DAYS]:
        del entry["dias"][day]
    _save(data)


def reset():
    _save({"desde": time.strftime("%Y-%m-%d"), "provedores": {}})


def view():
    """Resumo para o painel: uma linha por provedor e modelo, mais o total geral."""
    from . import config
    data = load()
    today = time.strftime("%Y-%m-%d")
    rows = []
    for provider, models in data["provedores"].items():
        for model, entry in models.items():
            day = entry["dias"].get(today, _empty())
            rows.append({"provedor": provider, "nome": config.label(provider), "modelo": model,
                         "total": entry["total"], "hoje": day})
    rows.sort(key=lambda r: -(r["total"].get("entrada", 0) + r["total"].get("saida", 0)))
    return {"desde": data.get("desde", ""), "linhas": rows[:20]}
