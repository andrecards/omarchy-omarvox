"""Orquestra um turno: texto -> plano -> barreira -> execução.

Cada mudança de fase vai para o state.json, que o QML desenha na ilha.
"""

import fcntl
import os
import shutil
import signal
import subprocess
import time

from . import agent, audio, auditoria, config, executor, fastpath, guard, modelos, paths, remoto, state
from .i18n import t as tr
from .text import strip_wake


def log(event, **data):
    """Registro encadeado por hash (veja auditoria.py); `origem` é voz ou remoto."""
    auditoria.append({"quando": time.strftime("%Y-%m-%dT%H:%M:%S"), "evento": event,
                      "origem": remoto.origin(), **data})


def notify(title, body):
    subprocess.run(["notify-send", "-a", "Marque", title, body[:300]],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


class _Lock:
    """Um turno por vez; um segundo pedido no meio é recusado (veja `text`)."""

    def __enter__(self):
        paths.ensure_dirs()
        self._acquired = False
        # "a": quem perde a disputa não trunca nada; o pid é de quem segura.
        self.handle = open(paths.LOCK_FILE, "a")
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.handle.close()
            return False
        self._acquired = True
        paths.PIPELINE_PID.write_text(str(os.getpid()))
        return True

    def __exit__(self, *exc):
        if self._acquired:  # só o dono apaga o pid e solta o lock
            paths.PIPELINE_PID.unlink(missing_ok=True)
            self.handle.close()


def _views(actions, extra):
    """Ações com descrição e risco para mostrar na ilha."""
    views = []
    for action in actions:
        level, reason = guard.classify(action, extra, remote=remoto.active())
        views.append({"descricao": executor.describe(action), "risco": level, "motivo": reason})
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
        return remoto.FAIL
    message = plan.get("resposta") or tr("done")
    if outputs:
        message += "\n" + "\n".join(outputs)[-300:]
    state.write(state.DONE, message, heard, views)
    return remoto.OK


def handle_plan(plan, request, heard, context):
    """Decide entre perguntar, recusar, pedir confirmação ou executar.
    Devolve o código de saída do turno (os de remoto.py: 0 ok, 1 falha, 3 aguarda, 4 bloqueado)."""
    cfg = config.load()
    if plan.get("pergunta"):
        state.save_pending({"tipo": "perguntar", "pedido": request, "contexto": context,
                            "pergunta": plan["pergunta"]})
        log("perguntou", ouvido=heard, pergunta=plan["pergunta"])
        state.write(state.ASK, plan["pergunta"], heard)
        return remoto.WAITING
    views = _views(plan["acoes"], cfg["barreira"])
    blocked = [v for v in views if v["risco"] == guard.BLOCKED]
    if blocked:
        log("bloqueou", ouvido=heard, acoes=plan["acoes"])
        state.write(state.ERROR, tr("blocked", details="; ".join(f"{v['descricao']} ({v['motivo']})" for v in blocked)),
                    heard, views)
        return remoto.BLOCKED
    if not plan["acoes"]:
        state.write(state.DONE, plan.get("resposta") or tr("nothing_to_do"), heard)
        return remoto.OK
    if any(v["risco"] == guard.HIGH for v in views):
        state.save_pending({"tipo": "confirmar", "plano": plan, "ouvido": heard, "origem": remoto.origin()})
        log("pediu-confirmacao", ouvido=heard, acoes=plan["acoes"])
        state.write(state.CONFIRM, plan.get("resposta") or tr("confirm_q"), heard, views)
        return remoto.WAITING
    return execute(plan, heard)


def handle_text(spoken):
    """Um turno a partir do texto (falado ou digitado). Devolve o código de saída."""
    heard = strip_wake(spoken, config.load()["nomes"])
    if not heard:
        state.write(state.ERROR, tr("not_understood"), spoken)
        return remoto.FAIL
    pending = state.load_pending()

    if remoto.active():
        # Pedido remoto nunca responde, confirma nem cancela o que espera no PC.
        if pending or audio.recorder_pid():
            log("recusou-remoto", ouvido=heard, motivo="pendente")
            return remoto.NO_RESULT
        if fastpath.is_cancel(heard):
            log("recusou-remoto", ouvido=heard, motivo="cancelar")
            state.write(state.ERROR, tr("remote_no_cancel"), heard)
            return remoto.NO_RESULT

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
            return remoto.FAIL
        log("tempo-ia", provedor=used, ms=int((time.monotonic() - started) * 1000))
    log("plano", ouvido=heard, provedor=used, plano=plan)
    return handle_plan(plan, request, heard, context)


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
    """Um turno a partir de texto; devolve o código de saída do turno, ou 5 (ocupado)
    se já havia outro em andamento (antes o pedido era descartado em silêncio)."""
    with _Lock() as acquired:
        return handle_text(spoken) if acquired else remoto.BUSY


def confirm():
    pending = state.load_pending()
    if not pending or pending.get("tipo") != "confirmar":
        return remoto.OK
    if remoto.active():
        log("recusou-remoto", ouvido=pending.get("ouvido"), motivo="confirmar")
        return remoto.NO_RESULT
    state.clear_pending()
    log("confirmado", ouvido=pending.get("ouvido"), pedido_origem=pending.get("origem", "voz"))
    return execute(pending["plano"], pending.get("ouvido", ""))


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
    if remoto.active():
        log("recusou-remoto", motivo="cancelar")
        return remoto.NO_RESULT
    audio.abort()
    _kill(paths.AGENT_PID, group=True)
    _kill(paths.PIPELINE_PID, group=False)
    state.clear_pending()
    state.write(state.DONE, message or tr("cancelled"))
    return remoto.OK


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
