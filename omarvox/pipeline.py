"""Orquestra um turno: texto -> plano -> barreira -> execução.

Cada mudança de fase vai para o state.json, que o QML desenha na ilha.
"""

import errno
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


# Códigos de saída de `omarvox confirmar` (documentados no --help e no README).
OK, FAILED, USAGE, WAITING, BLOCKED, BUSY, REFUSED, NOTHING = range(8)


_LOG_WARNED = False


def _errno_name(exc):
    return errno.errorcode.get(getattr(exc, "errno", None) or 0, type(exc).__name__)


def _warn_log_failed(exc):
    """Um aviso por sessão (marcador na pasta de runtime) de que o histórico não foi
    gravado. Só o motivo genérico: nunca o comando nem o texto do pedido."""
    global _LOG_WARNED
    if _LOG_WARNED:
        return
    _LOG_WARNED = True
    try:
        os.close(os.open(paths.RUNTIME / "log-falhou",
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
    except FileExistsError:
        return  # já avisado nesta sessão
    except OSError:
        pass  # sem marcador: avisa uma vez por processo
    try:
        notify(tr("log_failed_title"), tr("log_failed", reason=_errno_name(exc)))
    except OSError:  # sem notify-send
        pass


def log(event, **data):
    """Acrescenta ao histórico (JSON por linha). Nunca derruba o turno: se não dá para
    gravar (histórico é link simbólico, sem permissão, disco cheio…), avisa uma vez e segue."""
    record = {"quando": time.strftime("%Y-%m-%dT%H:%M:%S"), "evento": event, **data}
    line = json.dumps(record, ensure_ascii=False) + "\n"
    try:
        paths.ensure_dirs()
        # Histórico só seu: 0600 ao criar e, se já existia mais aberto, apertado.
        fd = os.open(paths.LOG_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(line)
    except OSError as exc:
        _warn_log_failed(exc)
        return False
    try:
        (paths.RUNTIME / "log-falhou").unlink(missing_ok=True)  # voltou a gravar: o próximo problema avisa de novo
    except OSError:
        pass
    return True


def notify(title, body):
    subprocess.run(["notify-send", "-a", "Omarvox", title, body[:300]],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


class _Lock:
    """Um turno por vez; quem chega no meio não ganha o lock (`__enter__` devolve False)."""

    def __enter__(self):
        self._acquired = False
        self.handle = None
        try:
            paths.ensure_dirs()
            # Anexar ("a"), nunca truncar: quem perde a disputa não mexe em nada do dono.
            fd = os.open(paths.LOCK_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                self.handle = os.fdopen(fd, "a")
            except BaseException:
                os.close(fd)
                raise
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:  # outro turno é o dono: é só "ocupado"
                self.handle.close()
                return False
            paths.PIPELINE_PID.write_text(str(os.getpid()))
        except OSError as exc:
            # Arquivo de lock ilegível ou link simbólico, pasta recusada, pid não gravável:
            # não adquiriu. Solta o que abriu, não apaga o pid de ninguém e registra o motivo.
            if self.handle is not None:
                self.handle.close()
            log("lock-indisponivel", motivo=_errno_name(exc))
            return False
        self._acquired = True
        return True

    def __exit__(self, *exc):
        if self._acquired:  # só o dono apaga o pid e solta o lock
            paths.PIPELINE_PID.unlink(missing_ok=True)
            self.handle.close()


def _views(actions, extra):
    """Ações com descrição e risco para mostrar na ilha.

    Comando de shell leva também o texto EXATO (`comando`, só com invisíveis
    escritos como \\u{hex}), o `tamanho`, `longo`, o `inicio` já cortado em lugar seguro
    com as `linhas_ocultas`, e `nao_ascii`: o que a IA escreveu em `descricao` é só um
    rótulo e não prova o que vai rodar. `abrir_url` leva o `host` (IDN em punycode).
    """
    views = []
    long = confirmacao.is_long(actions)
    for action in actions:
        level, reason = guard.classify(action, extra)
        view = {"descricao": executor.describe(action), "risco": level, "motivo": reason, "longo": long}
        cmd = confirmacao.command_of(action)
        if cmd is not None:
            view.update(comando=confirmacao.visible(cmd), nao_ascii=any(ord(c) > 127 for c in cmd),
                        **confirmacao.preview(cmd))
        elif action.get("tipo") == "abrir_url":
            view["host"] = confirmacao.host_of(action.get("url"))
        views.append(view)
    return views


def _confirm_message(actions, code, fallback=None):
    if confirmacao.has_hidden_actions(actions):
        return tr("confirm_many", count=len(actions), shown=confirmacao.SHOW_ACTIONS, code=code)
    if confirmacao.is_long(actions):
        return tr("confirm_long", size=confirmacao.total_size(actions), code=code)
    return fallback or tr("confirm_q")


def _write_confirm(pending, actions, views, heard, message=None):
    code = confirmacao.code_of(pending)
    is_long = confirmacao.is_long(actions)
    overlay_ok = confirmacao.overlay_allowed(actions)
    hidden = confirmacao.hidden_actions_count(actions)
    msg = message if (message is not None and overlay_ok) else _confirm_message(actions, code, message)
    state.write(
        state.CONFIRM, msg, heard, views,
        confirm_hash=code if overlay_ok else "",
        confirm_overlay=overlay_ok,
        confirm_longo=is_long,
        acoes_total=len(actions),
        acoes_ocultas=hidden,
    )


def execute(plan, heard):
    cfg = config.load()
    views = _views(plan["acoes"], cfg["barreira"])
    state.write(state.EXECUTING, plan.get("resposta") or tr("running"), heard, views)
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
        return FAILED
    message = plan.get("resposta") or tr("done")
    if outputs:
        message += "\n" + "\n".join(outputs)[-300:]
    state.write(state.DONE, message, heard, views)
    return OK


def handle_plan(plan, request, heard, context, origin="voz"):
    """Decide entre perguntar, recusar, pedir confirmação ou executar.
    `origin`: de onde veio o pedido ("voz" ou "texto"); fica registrado no plano pendente."""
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
        pending = confirmacao.new_pending(plan, heard, origin)
        state.save_pending(pending)
        log("pediu-confirmacao", ouvido=heard, acoes=plan["acoes"], sha256=pending["sha256"], origem=origin)
        _write_confirm(pending, plan["acoes"], views, heard, plan.get("resposta") or tr("confirm_q"))
        return
    execute(plan, heard)


def handle_text(spoken, origin="voz"):
    """Um turno a partir do texto (falado ou digitado). `origin`: "voz" ou "texto"."""
    heard = strip_wake(spoken, config.load()["nomes"])
    if not heard:
        state.write(state.ERROR, tr("not_understood"), spoken)
        return
    pending, status = state.read_pending()

    if status in ("inseguro", "corrompido"):
        # Um "sim" ou "não" sobre um arquivo em que não dá para confiar: recusa, não executa.
        if fastpath.yes_or_no(heard) is not None:
            return _refuse_confirmation("tampered", heard)
        state.clear_pending()

    if pending and pending.get("tipo") == "confirmar":
        # Só a frase inteira "sim"/"não" decide. Qualquer outra (inclusive "sim, mas primeiro…"
        # e "não sei") é assunto novo: descarta o plano que esperava e trata como pedido novo.
        # "sim" por voz/texto NÃO autoriza execução: exige interação confiável vinculada ao hash.
        answer = fastpath.yes_or_no(heard)
        if answer is True:
            actions, problem = confirmacao.verify(pending)
            if problem:
                return _refuse_confirmation({"adulterado": "tampered", "expirado": "expired"}[problem], heard)
            code = confirmacao.code_of(pending)
            views = _views(actions, config.load()["barreira"])
            log("confirmacao-voz-bloqueada", ouvido=heard, sha256=pending["sha256"], origem=origin)
            _write_confirm(pending, actions, views, pending.get("ouvido") or heard,
                           tr("confirm_trusted_required", code=code))
            return WAITING
        if answer is False:
            return cancel()
        state.clear_pending()
        pending = None

    if fastpath.is_cancel(heard):
        return cancel()

    request, context = heard, []
    if pending and pending.get("tipo") == "perguntar":
        asked, question, earlier = pending.get("pedido"), pending.get("pergunta"), pending.get("contexto", [])
        if isinstance(asked, str) and isinstance(question, str) and isinstance(earlier, list):
            request = asked
            context = earlier + [{"pergunta": question, "resposta": heard}]
        # pergunta malformada (arquivo mexido): descarta e trata como pedido novo, sem erro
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
    handle_plan(plan, request, heard, context, origin)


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
            # Outro turno está em andamento (ou o lock está inutilizável): a fala não executa
            # nada e não mexe no pending nem no estado dele. O áudio não fica no disco.
            paths.WAV_FILE.unlink(missing_ok=True)
            log("ocupado", origem="voz")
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
        handle_text(heard, "voz")


def toggle():
    if audio.recorder_pid():
        stop()
    else:
        listen()


def text(spoken):
    with _Lock() as acquired:
        if acquired:
            handle_text(spoken, "texto")


def _refuse_confirmation(reason, heard, details=""):
    """Plano pendente que não pode rodar: descarta, registra e avisa. Nada executa.
    Devolve o código de saída (BLOCKED se o guard bloqueou, senão REFUSED)."""
    state.clear_pending()
    log("recusou-confirmacao", ouvido=heard, motivo=reason)
    state.write(state.ERROR, tr(f"confirm_{reason}", details=details), heard)
    return BLOCKED if reason == "blocked" else REFUSED


def confirm(proof=None, from_overlay=False):
    """Executa o plano confirmado, depois de conferir o que foi mostrado.

    Lê o pending por um único descritor (`state.read_pending`) e executa SEMPRE as
    ações relidas e verificadas (hash, esquema, validade, guard), nunca uma
    reconstrução. `proof` é o prefixo do hash do plano exibido na ilha ou em
    `omarvox pendente` e é obrigatório para TODA confirmação (curta ou longa).
    Quando `from_overlay=True`, só autoriza planos inteiramente visíveis na ilha.

    Devolve o código de saída: OK, FAILED (a execução falhou), WAITING (faltou
    `proof` ou o plano exige revisão completa no terminal), BLOCKED (o guard
    bloqueia agora), REFUSED (expirado, adulterado ou hash não confere) ou
    NOTHING (nada aguardando). Quem já tem o lock do pipeline chama esta função
    direto; a CLI usa `confirm_locked`.
    """
    pending, status = state.read_pending()
    if status == "ausente" or (status == "ok" and pending.get("tipo") != "confirmar"):
        return NOTHING
    if status != "ok":  # link simbólico, hardlink, dono/modo errado, ilegível
        return _refuse_confirmation("tampered", "")
    heard = pending.get("ouvido") if isinstance(pending.get("ouvido"), str) else ""
    actions, problem = confirmacao.verify(pending)
    if problem:
        return _refuse_confirmation({"adulterado": "tampered", "expirado": "expired"}[problem], heard)
    views = _views(actions, config.load()["barreira"])
    blocked = [v for v in views if v["risco"] == guard.BLOCKED]
    if blocked:
        return _refuse_confirmation("blocked", heard, "; ".join(v["motivo"] for v in blocked))
    if from_overlay and not confirmacao.overlay_allowed(actions):
        log("confirmacao-overlay-bloqueada", ouvido=heard, sha256=pending["sha256"])
        _write_confirm(pending, actions, views, heard)
        return WAITING
    code = confirmacao.code_of(pending)
    cleaned_proof = str(proof or "").strip()
    if len(cleaned_proof) < confirmacao.MIN_PROOF:
        _write_confirm(pending, actions, views, heard, tr("confirm_need_hash", code=code))  # continua pendente
        return WAITING
    if not confirmacao.proof_ok(pending, cleaned_proof):
        return _refuse_confirmation("mismatch", heard)
    state.clear_pending()
    log("confirmado", ouvido=heard, sha256=pending["sha256"], origem=pending["origem"])
    return execute({"resposta": pending["plano"].get("resposta") or "", "acoes": actions}, heard)


def confirm_locked(proof=None, from_overlay=False):
    """`omarvox confirmar` pela CLI: pega o lock do pipeline (um turno por vez) e confirma.
    BUSY se outro turno (pedido, gravação, execução) está em andamento."""
    with _Lock() as acquired:
        return confirm(proof, from_overlay=from_overlay) if acquired else BUSY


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
