"""Orquestra um turno: texto -> plano -> barreira -> execução.

Cada mudança de fase vai para o state.json, que o QML desenha na ilha.
"""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import time

from . import agent, audio, config, confirmacao, executor, fastpath, guard, modelos, paths, state
from .i18n import t as tr
from .text import strip_wake


def log(event, **data):
    paths.ensure_dirs()
    record = {"quando": time.strftime("%Y-%m-%dT%H:%M:%S"), "evento": event, **data}
    with open(paths.LOG_FILE, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def notify(title, body):
    subprocess.run(["notify-send", "-a", "Omarvox", title, body[:300]],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


class _Lock:
    """Um turno por vez; um segundo pedido no meio é ignorado."""

    def __enter__(self):
        paths.ensure_dirs()
        self.handle = open(paths.LOCK_FILE, "w")
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.handle.close()
            return False
        paths.PIPELINE_PID.write_text(str(os.getpid()))
        return True

    def __exit__(self, *exc):
        paths.PIPELINE_PID.unlink(missing_ok=True)
        self.handle.close()


def _views(actions, extra):
    """Ações com descrição e risco para mostrar na ilha.

    Comando de shell leva também o texto EXATO (`comando`, só com invisíveis
    escritos como \\u{hex}), o `tamanho` e `longo`: o que a IA escreveu em
    `descricao` é só um rótulo e não prova o que vai rodar.
    """
    views = []
    long = confirmacao.is_long(actions)
    for action in actions:
        level, reason = guard.classify(action, extra)
        view = {"descricao": executor.describe(action), "risco": level, "motivo": reason}
        cmd = confirmacao.command_of(action)
        if cmd is not None:
            view.update(comando=confirmacao.visible(cmd), tamanho=len(cmd), longo=long)
        views.append(view)
    return views


def execute(plan, heard):
    cfg = config.load()
    views = _views(plan["acoes"], cfg["barreira"])
    state.write(state.EXECUTING, plan.get("resposta") or tr("running"), heard, views)
    if any(v["risco"] == guard.MEDIUM for v in views):
        notify(tr("notify_will_run"), "\n".join(v["descricao"] for v in views))
    outputs, failures = [], []
    for action, view in zip(plan["acoes"], views):
        try:
            output = executor.run(action)
            if output:
                outputs.append(output)
        except (executor.ExecError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"{view['descricao']}: {exc}")
    log("executou", ouvido=heard, acoes=plan["acoes"], saidas=outputs, falhas=failures)
    if failures:
        state.write(state.ERROR, tr("failed", details="; ".join(failures)), heard, views)
        return
    message = plan.get("resposta") or tr("done")
    if outputs:
        message += "\n" + "\n".join(outputs)[-300:]
    state.write(state.DONE, message, heard, views)


def handle_plan(plan, request, heard, context):
    """Decide entre perguntar, recusar, pedir confirmação ou executar."""
    cfg = config.load()
    if plan.get("pergunta"):
        state.save_pending({"tipo": "perguntar", "pedido": request, "contexto": context,
                            "pergunta": plan["pergunta"]})
        log("perguntou", ouvido=heard, pergunta=plan["pergunta"])
        state.write(state.ASK, plan["pergunta"], heard)
        return
    views = _views(plan["acoes"], cfg["barreira"])
    blocked = [v for v in views if v["risco"] == guard.BLOCKED]
    if blocked:
        log("bloqueou", ouvido=heard, acoes=plan["acoes"])
        state.write(state.ERROR, tr("blocked", details="; ".join(f"{v['descricao']} ({v['motivo']})" for v in blocked)),
                    heard, views)
        return
    if not plan["acoes"]:
        state.write(state.DONE, plan.get("resposta") or tr("nothing_to_do"), heard)
        return
    if any(v["risco"] == guard.HIGH for v in views):
        pending = confirmacao.new_pending(plan, heard)
        state.save_pending(pending)
        log("pediu-confirmacao", ouvido=heard, acoes=plan["acoes"], acoes_sha256=pending["acoes_sha256"])
        state.write(state.CONFIRM, plan.get("resposta") or tr("confirm_q"), heard, views)
        return
    execute(plan, heard)


def handle_text(spoken):
    """Um turno a partir do texto (falado ou digitado)."""
    heard = strip_wake(spoken, config.load()["nomes"])
    if not heard:
        state.write(state.ERROR, tr("not_understood"), spoken)
        return
    pending = state.load_pending()

    if pending and pending.get("tipo") == "confirmar":
        answer = fastpath.yes_or_no(heard)
        if answer is True:
            return confirm()
        if answer is False:
            return cancel()
        # Outra frase: descarta a confirmação e trata como pedido novo.
        state.clear_pending()
        pending = None

    if fastpath.is_cancel(heard):
        return cancel()

    request, context = heard, []
    if pending and pending.get("tipo") == "perguntar":
        request = pending["pedido"]
        context = pending.get("contexto", []) + [{"pergunta": pending["pergunta"], "resposta": heard}]
    state.clear_pending()

    plan, used = (None, "fast-path") if context else (fastpath.match(heard), "fast-path")
    if plan is None:
        provider = config.load()["provedor"]
        state.write(state.THINKING, tr("thinking_with", provider=config.label(provider)), heard)

        def switched(other):
            state.write(state.THINKING, tr("provider_switch", failed=config.label(provider), other=config.label(other)), heard)

        started = time.monotonic()
        try:
            plan, used = agent.plan_with_fallback(request, context, on_switch=switched)
        except agent.AgentError as exc:
            log("erro-ia", ouvido=heard, erro=str(exc))
            state.write(state.ERROR, str(exc), heard)
            return
        log("tempo-ia", provedor=used, ms=int((time.monotonic() - started) * 1000))
    log("plano", ouvido=heard, provedor=used, plano=plan)
    handle_plan(plan, request, heard, context)


def listen():
    current = state.read().get("fase")
    if current in (state.THINKING, state.EXECUTING, state.TRANSCRIBING):
        return
    try:
        audio.start()
    except OSError as exc:
        state.write(state.ERROR, tr("record_failed", error=exc), "")
        return
    pending = state.load_pending()
    message = tr("answer_now") if pending else tr("listening")
    state.write(state.LISTENING, message, "" if not pending else None)


def stop():
    """Termina a gravação agora (apertar de novo, botão Parar)."""
    audio.finish()


def process_recording():
    """Chamado pelo gravador: transcreve o WAV e executa o pedido."""
    with _Lock() as acquired:
        if not acquired:
            return
        state.write(state.TRANSCRIBING, tr("transcribing"), "")
        try:
            heard = audio.transcribe(paths.WAV_FILE)
        except (audio.AudioError, OSError, subprocess.SubprocessError) as exc:
            state.write(state.ERROR, str(exc), "")
            return
        finally:
            paths.WAV_FILE.unlink(missing_ok=True)
        log("ouviu", texto=heard)
        handle_text(heard)


def toggle():
    if audio.recorder_pid():
        stop()
    else:
        listen()


def text(spoken):
    with _Lock() as acquired:
        if acquired:
            handle_text(spoken)


def _refuse_confirmation(reason, heard, details=""):
    """Plano pendente que não pode rodar: descarta, registra e avisa. Nada executa."""
    state.clear_pending()
    log("recusou-confirmacao", ouvido=heard, motivo=reason)
    state.write(state.ERROR, tr(f"confirm_{reason}", details=details), heard)


def confirm(proof=None):
    """Executa o plano confirmado, depois de conferir o que foi mostrado.

    Roda SEMPRE as ações relidas e verificadas (hash, esquema, validade, guard),
    nunca uma reconstrução. `proof` é o prefixo do hash de `omarvox pendente`:
    sem ele, plano longo fica pendente (o usuário precisa abrir o detalhe).
    """
    pending = state.load_pending()
    if not pending or pending.get("tipo") != "confirmar":
        return
    heard = pending.get("ouvido", "") if isinstance(pending.get("ouvido", ""), str) else ""
    actions, problem = confirmacao.verify(pending)
    if problem:
        return _refuse_confirmation({"adulterado": "tampered", "expirado": "expired"}[problem], heard)
    views = _views(actions, config.load()["barreira"])
    blocked = [v for v in views if v["risco"] == guard.BLOCKED]
    if blocked:
        return _refuse_confirmation("blocked", heard, "; ".join(v["motivo"] for v in blocked))
    if confirmacao.is_long(actions) and not confirmacao.proof_ok(pending, proof):
        state.write(state.CONFIRM, tr("confirm_long_hint"), heard, views)  # continua pendente
        return
    state.clear_pending()
    log("confirmado", ouvido=heard, acoes_sha256=pending["acoes_sha256"])
    execute({"resposta": pending["plano"].get("resposta") or "", "acoes": actions}, heard)


def _kill(pid_file, group):
    try:
        pid = int(pid_file.read_text())
    except (OSError, ValueError):
        return
    if pid == os.getpid():
        return
    try:
        if group:
            os.killpg(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    pid_file.unlink(missing_ok=True)


def cancel(message=None):
    audio.abort()
    _kill(paths.AGENT_PID, group=True)
    _kill(paths.PIPELINE_PID, group=False)
    state.clear_pending()
    state.write(state.DONE, message or tr("cancelled"))


def probe():
    """Testa todos os provedores e avisa o resultado por notificação."""
    paths.ensure_dirs()
    paths.PROBING.touch()
    state.refresh()
    try:
        results = agent.probe_all()
        modelos.refresh()
    finally:
        paths.PROBING.unlink(missing_ok=True)
        state.refresh()
    lines = []
    for provider, result in results.items():
        mark = f"✓ {result['ms'] / 1000:.1f}s" if result["ok"] else f"✗ {result['erro'][:60]}"
        lines.append(f"{config.label(provider)}: {mark}")
    notify(tr("notify_tested"), "\n".join(lines) or tr("no_providers"))
    return results


def open_config():
    path = config.ensure_file()
    subprocess.Popen(["uwsm-app", "--", "xdg-terminal-exec", "nvim", str(path)] if shutil.which("nvim")
                     else ["uwsm-app", "--", "xdg-open", str(path)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def _alive(pid_file):
    try:
        os.kill(int(pid_file.read_text()), 0)
        return True
    except (OSError, ValueError):
        return False


def init():
    """Ao carregar o shell: estado no formato atual, provedores e escuta em dia.

    Um pedido em andamento é preservado; uma fase que ficou para trás (shell
    reiniciado no meio) volta para parado.
    """
    if _alive(paths.PIPELINE_PID) or audio.recorder_pid():
        state.refresh()
    else:
        state.write(state.IDLE, "", "")


def dismiss():
    """Fecha a ilha sem mexer em nada (usado depois de concluído/erro)."""
    if state.read().get("fase") in (state.DONE, state.ERROR):
        state.write(state.IDLE, "", "")
