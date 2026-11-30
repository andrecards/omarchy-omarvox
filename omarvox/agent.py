"""Pede o plano ao provedor de IA escolhido.

A IA roda sem ferramentas (ou com sandbox somente leitura) e só devolve JSON.
Quem executa é o Omarvox, depois da barreira; a IA nunca toca no sistema.
"""

import glob
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from . import apps, config, consumo, i18n, motor, paths
from .i18n import t as tr

MAX_ACTIONS = 8
MAX_TEXT = 2000
AI_TYPES = ("abrir_app", "abrir_url", "comando", "terminal")


class AgentError(Exception):
    """Falha da IA. `code` resume o motivo para o painel: login, broken,
    limit, timeout, missing, plan ou failed."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


SYSTEM_PROMPT = """You are the planner of Omarvox, the voice assistant for Omarchy \
(Arch Linux + Hyprland). The user is "{user}", home {home}, with no root access.
You get a spoken request (the transcript may have errors) and return ONLY one JSON object, \
no markdown, nothing before or after it, in this shape:

{{"resposta": "short sentence saying what will be done, or answering the question",
 "pergunta": null,
 "acoes": [ ... ]}}

Write "resposta", "pergunta" and every "descricao" in {language}. Keep the JSON keys exactly as shown.

Allowed actions:
- {{"tipo": "abrir_app", "app": "<exact name of an app from the list>"}}
- {{"tipo": "abrir_url", "url": "https://..."}}
- {{"tipo": "comando", "cmd": "<bash command>", "descricao": "<what it does>"}}  (runs in the background; its output is shown)
- {{"tipo": "terminal", "cmd": "<bash command>", "descricao": "<what it does>"}}  (opens a visible terminal running it; \
use it for interactive, long or verbose commands; Omarvox keeps the terminal open at the end, don't add read/pause)

Rules:
- If the request is ambiguous or misses essential information, do NOT guess: return "acoes": [] and \
"pergunta": "<one short question>".
- If it's just a question (time, math, short explanation), answer in "resposta" with "acoes": [].
- Never use sudo, pkexec, su, pacman -S/-R, yay, systemctl without --user, and never touch /etc, /usr, /boot, \
~/.ssh or ~/.gnupg. Those are blocked and the whole plan is refused.
- Prefer the omarchy-* commands listed below, and Hyprland through \
`hyprctl dispatch '<Lua expression>'` (e.g. hl.dsp.window.close(), hl.dsp.window.float({{ action = "toggle" }})).
- To open files or folders use `xdg-open <path>`.
- At most 8 actions. Short, safe commands. Don't invent apps that aren't in the list.
"""


def _omarchy_commands():
    lines = []
    for path in sorted(glob.glob("/usr/bin/omarchy-*")):
        summary = ""
        try:
            with open(path, encoding="utf-8", errors="ignore") as handle:
                for _ in range(8):
                    line = handle.readline()
                    if line.startswith("# omarchy:summary="):
                        summary = line.split("=", 1)[1].strip()
                        break
        except OSError:
            continue
        if summary and "factory-reset" not in path:
            lines.append(f"{Path(path).name}: {summary}")
    return lines


def static_context():
    """Parte fixa do prompt (regras, apps, comandos): igual em todo pedido, vai
    como prompt de sistema no motor quente para o provedor usar o cache."""
    home = str(Path.home())
    parts = [SYSTEM_PROMPT.format(user=os.environ.get("USER") or Path(home).name, home=home,
                                  language=i18n.ai_language())]
    extra = str(config.load().get("instrucoes_extras") or "").strip()
    if extra:
        parts.append("User's own rules:\n" + extra[:4000])
    parts.append("Installed apps: " + ", ".join(apps.names()[:250]))
    parts.append("Available omarchy-* commands:\n" + "\n".join(_omarchy_commands()[:260]))
    return "\n\n".join(parts)


def request_text(request, context=None):
    parts = []
    if context:
        parts.append("Conversation so far:")
        for turn in context:
            parts.append(f"- You asked: {turn['pergunta']}\n- The user answered: {turn['resposta']}")
    parts.append(f"User's request: {request}")
    return "\n".join(parts)


def build_prompt(request, context=None):
    return static_context() + "\n\n" + request_text(request, context)


def command_for(provider, model, prompt, out_file):
    """argv do provedor. A IA só planeja: sem ferramentas ou somente leitura."""
    if provider == "claude":
        # Sem --bare: ele pula o login OAuth. "project" evita os hooks do
        # usuário, e a pasta de trabalho é temporária, sem configuração.
        argv = ["claude", "-p", "--setting-sources", "project", "--strict-mcp-config", "--tools", "",
                "--no-session-persistence", "--effort", "low", "--output-format", "json"]
        return argv + (["--model", model] if model else []) + [prompt]
    if provider == "antigravity":
        # Modo plan + sandbox: o agente não edita nem roda comandos que mudam algo.
        argv = ["agy", "--mode", "plan", "--sandbox", "--output-format", "json"]
        return argv + (["--model", model] if model else []) + ["-p", prompt]
    if provider == "codex":
        argv = ["codex", "exec", "--skip-git-repo-check", "--ephemeral",
                "--sandbox", "read-only", "-o", out_file]
        return argv + (["-m", model] if model else []) + [prompt]
    if provider == "gemini":
        argv = ["gemini", "--approval-mode", "default"]
        return argv + (["-m", model] if model else []) + ["-p", prompt]
    if provider == "opencode":
        argv = ["opencode", "run", "--agent", "plan"]
        return argv + (["-m", model] if model else []) + [prompt]
    if provider == "omp":
        argv = ["omp", "-p", "--no-tools", "--no-session", "--no-skills", "--no-rules",
                "--no-context-files", "--no-extensions", "--no-lsp"]
        return argv + (["--model", model] if model else []) + [prompt]
    if provider == "pi":
        argv = ["pi", "-p", "--no-tools", "--no-session", "--no-extensions", "--no-skills", "--no-mcp"]
        return argv + (["--model", model] if model else []) + [prompt]
    raise AgentError(f"provedor desconhecido: {provider}")


# ---------------------------------------------------------------- local

LOCAL_PORTS = (11434, 8080, 1234, 8000, 39281)


def _http_json(url, payload=None, timeout=2.0):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(2_000_000))


def local_endpoint(cfg_local):
    """(url_base, modelo) de um servidor local compatível com OpenAI, ou None."""
    configured = (cfg_local or {}).get("url") or ""
    candidates = [configured.rstrip("/")] if configured else [f"http://127.0.0.1:{p}/v1" for p in LOCAL_PORTS]
    for base in candidates:
        try:
            models = _http_json(base + "/models", timeout=0.6).get("data") or []
        except (OSError, ValueError, AttributeError):
            continue
        model = (cfg_local or {}).get("modelo") or (models[0].get("id") if models else "")
        if model:
            return base, model
    return None


def _plan_local(cfg_local, prompt, timeout):
    found = local_endpoint(cfg_local)
    if not found:
        raise AgentError(tr("err_no_local"), "missing")
    base, model = found
    try:
        reply = _http_json(base + "/chat/completions", {
            "model": model, "temperature": 0, "stream": False,
            "messages": [{"role": "user", "content": prompt}],
        }, timeout=timeout)
        return reply["choices"][0]["message"]["content"] or "", consumo.from_openai(reply)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise AgentError(tr("err_local", details=str(exc)[:150])) from exc


# ---------------------------------------------------------------- execução

def _run_cli(provider, model, prompt, timeout, track=True):
    paths.ensure_dirs()
    with tempfile.TemporaryDirectory(dir=paths.RUNTIME) as workdir:
        out_file = os.path.join(workdir, "resposta.txt")
        argv = command_for(provider, model, prompt, out_file)
        try:
            proc = subprocess.Popen(argv, cwd=workdir, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, start_new_session=True)
        except (FileNotFoundError, PermissionError) as exc:
            raise AgentError(tr("err_missing", name=config.label(provider)), "missing") from exc
        if track:  # para `omarvox cancelar` conseguir matar a IA
            paths.AGENT_PID.write_text(str(proc.pid))
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.communicate()
            raise AgentError(tr("err_timeout", name=config.label(provider), seconds=timeout), "timeout")
        finally:
            if track:
                paths.AGENT_PID.unlink(missing_ok=True)
        if os.path.exists(out_file):
            stdout = Path(out_file).read_text() or stdout
        if proc.returncode != 0 and "{" not in stdout:
            raise friendly_error(provider, (stderr or "") + "\n" + (stdout or ""))
        return _cold_output(provider, stdout)


def _cold_output(provider, stdout):
    """(texto, consumo) da saída de uma CLI rodada a frio."""
    if provider in ("claude", "antigravity"):
        try:
            data = json.loads(stdout)
        except ValueError:
            return stdout, None
        if provider == "claude":
            return str(data.get("result") or ""), consumo.from_claude(data)
        return str(data.get("response") or ""), consumo.from_antigravity(data)
    return stdout, None  # os outros não informam tokens: conta só o pedido


_LOGIN = re.compile(r"401|unauthori[sz]ed|not logged|/login|api key|api_key|models\.yml|no models available|"
                    r"authenticat|credential", re.IGNORECASE)
_BROKEN = re.compile(r"no such file|arquivo ou diret[oó]rio inexistente|command not found|não encontrado", re.IGNORECASE)
_LIMIT = re.compile(r"429|rate.?limit|quota|usage limit|limite", re.IGNORECASE)


def friendly_error(provider, output):
    """AgentError com uma frase curta (e o código) para mostrar no painel."""
    name, binary = config.label(provider), config.BINARIES.get(provider, provider)
    if _LOGIN.search(output):
        return AgentError(tr("err_login", name=name, binary=binary), "login")
    if _BROKEN.search(output):
        return AgentError(tr("err_broken", name=name, binary=binary), "broken")
    if _LIMIT.search(output):
        return AgentError(tr("err_limit", name=name), "limit")
    lines = [l.strip() for l in output.strip().splitlines() if l.strip()]
    return AgentError(tr("err_failed", name=name, details=(lines[-1] if lines else "?")[:160]))


def raw_plan(provider, model, prompt, cfg, timeout, track=True):
    if provider == "local":
        return _plan_local(cfg.get("local"), prompt, timeout)
    return _run_cli(provider, model, prompt, timeout, track)


def extract_json(output):
    """Primeiro objeto JSON válido do texto (a IA às vezes cerca com ```)."""
    text = re.sub(r"```(?:json)?", "", output or "")
    decoder = json.JSONDecoder()
    for start in [m.start() for m in re.finditer(r"\{", text)]:
        try:
            value, _ = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(value, dict) and ("acoes" in value or "resposta" in value or "pergunta" in value):
            return value
    raise AgentError(tr("err_no_json"), "plan")


def _short(value, limit):
    return value if isinstance(value, str) and len(value) <= limit else None


def validate(plan):
    """Plano limpo ou AgentError. Nada fora do esquema chega ao executor."""
    if not isinstance(plan, dict):
        raise AgentError(tr("err_bad_plan", details="plano inválido"), "plan")
    resposta = plan.get("resposta") or ""
    pergunta = plan.get("pergunta") or None
    acoes = plan.get("acoes") or []
    if _short(resposta, 400) is None:
        raise AgentError(tr("err_bad_plan", details="resposta inválida"), "plan")
    if pergunta is not None and (_short(pergunta, 400) is None or not pergunta.strip()):
        raise AgentError(tr("err_bad_plan", details="pergunta inválida"), "plan")
    if not isinstance(acoes, list) or len(acoes) > MAX_ACTIONS:
        raise AgentError(tr("err_bad_plan", details="lista de ações inválida"), "plan")
    clean = []
    for action in acoes:
        if not isinstance(action, dict) or action.get("tipo") not in AI_TYPES:
            raise AgentError(tr("err_bad_plan", details="ação de tipo não permitido"), "plan")
        kind = action["tipo"]
        if kind == "abrir_app":
            item = {"tipo": kind, "app": _short(action.get("app"), 120)}
        elif kind == "abrir_url":
            item = {"tipo": kind, "url": _short(action.get("url"), MAX_TEXT)}
        else:
            item = {"tipo": kind, "cmd": _short(action.get("cmd"), MAX_TEXT),
                    "descricao": _short(action.get("descricao") or "", 300)}
        if any(v is None for v in item.values()):
            raise AgentError(tr("err_bad_plan", details="ação com campo inválido"), "plan")
        if kind in ("comando", "terminal") and ("\x00" in item["cmd"] or not item["cmd"].strip()):
            raise AgentError(tr("err_bad_plan", details="comando vazio ou inválido"), "plan")
        clean.append(item)
    if not resposta and not pergunta and not clean:
        raise AgentError(tr("err_bad_plan", details="plano vazio"), "plan")
    return {"resposta": resposta.strip(), "pergunta": pergunta.strip() if pergunta else None, "acoes": clean}


def plan(provider, request, context=None, cfg=None):
    """Plano validado do provedor escolhido."""
    cfg = cfg or config.load()
    model = cfg["modelos"].get(provider) or ""
    timeout = int(cfg["tempo_limite_ia"])
    try:
        answer = motor.ask(provider, model, static_context(), request_text(request, context), timeout)
    except motor.MotorError as exc:
        raise AgentError(tr("err_failed", name=config.label(provider), details=str(exc)[:160]), exc.code) from exc
    if answer is None:  # motor desligado ou provedor sem modo quente
        answer = raw_plan(provider, model, build_prompt(request, context), cfg, timeout)
    output, usage = answer
    consumo.record(provider, model, usage)
    return validate(extract_json(output))


def plan_with_fallback(request, context=None, on_switch=None):
    """Tenta o provedor escolhido; se falhar, os outros que passaram no teste.

    Devolve (plano, provedor_usado). Erro de plano (JSON ruim) também troca,
    porque outro modelo costuma acertar o formato.
    """
    cfg = config.load()
    chosen = cfg["provedor"]
    ready = [p for p in ready_providers() if p != chosen]
    # Escolhido que falhou no último teste (sem login, quebrado) é pulado na
    # hora, para não esperar a CLI desistir. Sem alternativa, tenta mesmo assim.
    failed_probe = load_probe().get(chosen, {}).get("ok") is False
    order = ready if failed_probe and ready else [chosen] + ready
    errors = []
    for provider in order[:3]:
        if provider != chosen and on_switch:
            on_switch(provider)
        try:
            return plan(provider, request, context, cfg), provider
        except AgentError as exc:
            errors.append(f"{provider}: {exc}")
    raise AgentError(" | ".join(errors)[:400])


# ---------------------------------------------------------------- teste

PROBE_FILE = paths.STATE_DIR / "provedores.json"
PROBE_PROMPT = 'Responda SOMENTE com este JSON e nada mais: {"resposta": "ok", "pergunta": null, "acoes": []}'


def load_probe():
    try:
        data = json.loads(PROBE_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def available():
    """Provedores que existem nesta máquina (binário no PATH ou servidor local)."""
    found = [p for p in config.PROVIDERS if p != "local" and shutil.which(config.BINARIES[p])]
    if local_endpoint(config.load().get("local")):
        found.append("local")
    return found


def ready_providers():
    """Provedores que passaram no último teste, do mais rápido ao mais lento."""
    probe = load_probe()
    hidden = set(config.load().get("ocultos") or [])
    ok = [(p, r.get("ms", 0)) for p, r in probe.items() if r.get("ok") and p in available() and p not in hidden]
    return [p for p, _ in sorted(ok, key=lambda item: item[1])]


def probe_one(provider, cfg):
    started = time.monotonic()
    try:
        model = cfg["modelos"].get(provider) or ""
        output, usage = raw_plan(provider, model, PROBE_PROMPT, cfg, 90, track=False)
        consumo.record(provider, model, usage)
        validate(extract_json(output))
        return {"ok": True, "ms": int((time.monotonic() - started) * 1000), "erro": "", "codigo": "ready"}
    except AgentError as exc:
        return {"ok": False, "ms": int((time.monotonic() - started) * 1000), "erro": str(exc)[:200], "codigo": exc.code}


def probe_all(on_result=None):
    """Testa cada provedor instalado em paralelo e grava o resultado."""
    from concurrent.futures import ThreadPoolExecutor
    cfg = config.load()
    providers = available()
    results = {}
    with ThreadPoolExecutor(max_workers=max(1, len(providers))) as pool:
        futures = {pool.submit(probe_one, p, cfg): p for p in providers}
        for future, provider in futures.items():
            results[provider] = dict(future.result(), quando=time.strftime("%Y-%m-%dT%H:%M:%S"))
            if on_result:
                on_result(provider, results[provider])
    paths.ensure_dirs()
    PROBE_FILE.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    return results
