"""Testes da ponte OpenBot ↔ terminal: log encadeado, entrada remota e webhook.

Rodar: python3 -B -m unittest discover -s tests (na raiz do projeto).
O segredo e a URL aqui são fictícios e nenhum teste sai para a rede: o
"webhook" é um servidor HTTP em 127.0.0.1.
"""

import hashlib
import hmac
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["MARQUE_LANGUAGE"] = "pt-BR"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from marque import agent, auditoria, executor, guard, openbot, paths, pipeline, remoto, state  # noqa: E402

SECRET = "segredo-ficticio-0123456789abcdef"  # exemplo fictício


def patched_paths(tmp):
    return mock.patch.multiple(
        paths, RUNTIME=tmp, STATE_DIR=tmp, CONFIG_DIR=tmp, STATE_FILE=tmp / "state.json",
        PENDING_FILE=tmp / "pending.json", LOG_FILE=tmp / "log.jsonl", CONFIG_FILE=tmp / "config.json",
        PIPELINE_PID=tmp / "p.pid", AGENT_PID=tmp / "a.pid", RECORDER_PID=tmp / "r.pid",
        LOCK_FILE=tmp / "lock")


def read_log(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        patcher = patched_paths(self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)

    @property
    def log_path(self):
        return self.tmp / "log.jsonl"


class AuditTest(TempCase):
    def fill(self, count=4):
        for n in range(count):
            auditoria.append({"quando": "t", "evento": f"e{n}", "origem": "voz", "n": n})

    def lines(self):
        return self.log_path.read_text().splitlines()

    def write_lines(self, lines):
        self.log_path.write_text("\n".join(lines) + "\n")

    def test_chain_is_linked_and_verifies(self):
        self.fill()
        records = read_log(self.log_path)
        self.assertEqual(records[0]["anterior"], auditoria.GENESIS)
        self.assertEqual([r["anterior"] for r in records[1:]], [r["hash"] for r in records[:-1]])
        result = auditoria.verify()
        self.assertTrue(result["ok"])
        self.assertEqual((result["encadeados"], result["legados"]), (4, 0))
        self.assertEqual(result["ultimo_hash"], records[-1]["hash"])

    def test_edited_record_breaks_chain(self):
        self.fill()
        lines = self.lines()
        lines[1] = lines[1].replace('"n": 1', '"n": 99')
        self.assertNotEqual(lines[1], self.lines()[1])
        self.write_lines(lines)
        result = auditoria.verify()
        self.assertFalse(result["ok"])
        self.assertEqual(result["quebra"]["linha"], 2)

    def test_removed_and_reordered_records_break_chain(self):
        self.fill()
        lines = self.lines()
        self.write_lines(lines[:1] + lines[2:])
        self.assertEqual(auditoria.verify()["quebra"]["linha"], 2)
        self.write_lines([lines[0], lines[2], lines[1], lines[3]])
        self.assertFalse(auditoria.verify()["ok"])

    def test_garbage_and_unchained_line_after_chain(self):
        self.fill(2)
        with open(self.log_path, "a") as handle:
            handle.write("isto não é json\n")
        self.assertEqual(auditoria.verify()["quebra"]["linha"], 3)
        self.write_lines(self.lines()[:2] + ['{"evento":"sem hash"}'])
        self.assertEqual(auditoria.verify()["quebra"]["linha"], 3)

    def test_legacy_lines_before_the_chain_are_accepted(self):
        self.write_lines(['{"quando":"x","evento":"velho"}', '{"quando":"y","evento":"velho2"}'])
        self.fill(2)
        result = auditoria.verify()
        self.assertTrue(result["ok"])
        self.assertEqual((result["legados"], result["encadeados"]), (2, 2))

    def test_concurrent_appends_keep_one_chain(self):
        def worker():
            for n in range(25):
                auditoria.append({"evento": "x", "n": n})
        threads = [threading.Thread(target=worker) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        result = auditoria.verify()
        self.assertTrue(result["ok"], result["quebra"])
        self.assertEqual(result["encadeados"], 100)

    def test_log_records_origin_and_is_private(self):
        pipeline.log("teste")
        with mock.patch.dict(os.environ, {remoto.ENV: "remoto"}):
            pipeline.log("teste2")
        self.assertEqual([r["origem"] for r in read_log(self.log_path)], ["voz", "remoto"])
        self.assertEqual(self.log_path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(auditoria.verify()["ok"])


class ParseTest(unittest.TestCase):
    def test_accepts_only_texto_and_status(self):
        self.assertEqual(remoto.parse("status"), ("status", None))
        self.assertEqual(remoto.parse("texto abra o terminal"), ("texto", "abra o terminal"))
        self.assertEqual(remoto.parse('texto diga "oi" e \'tchau\''), ("texto", 'diga "oi" e \'tchau\''))

    def test_hostile_input_is_refused(self):
        hostile = [
            "", "   ", None, "texto", "texto   ", "status; id", "status extra", "status\nid",
            "texto abra\nsudo reboot", "texto abra\x00x", "texto $(id)", "texto `id`", "texto ${HOME}",
            "texto abra; rm -rf ~", "texto abra | sh", "texto abra > /etc/x", "texto a\\nb",
            "texto abra\tx", "texto abra‮x", "texto " + "a" * (remoto.MAX_REQUEST + 1),
            "sudo reboot", "sudo texto x", "confirmar", "cancelar", "ouvir", "config", "bash -c id",
            "'status'", '"texto" x', "TEXTO x", "texto;id", "texto\tx", "-h", "../bin/marque texto x",
            "statusx", "textox abra", "/bin/sh", "eval texto x", "env X=1 status",
        ]
        for command in hostile:
            with self.subTest(command=command), self.assertRaises(remoto.Refused):
                remoto.parse(command)

    def test_refusal_does_not_run_anything(self):
        runner = mock.Mock()
        for command in ("sudo reboot", "texto $(touch /tmp/x)", "status; id", None):
            code, body = remoto.handle(command, runner=runner)
            self.assertEqual((code, body["resultado"], body["ok"]), (remoto.USAGE, "uso", False))
            self.assertNotIn(command or "", json.dumps(body)) if command else None
        runner.assert_not_called()


class GuardRemoteTest(unittest.TestCase):
    def test_medium_command_needs_confirmation_only_when_remote(self):
        action = {"tipo": "comando", "cmd": "ls ~/Downloads"}
        self.assertEqual(guard.classify(action)[0], guard.MEDIUM)
        self.assertEqual(guard.classify(action, remote=True)[0], guard.HIGH)
        self.assertIn("remoto", guard.classify(action, remote=True)[1])

    def test_other_levels_do_not_change(self):
        for action, level in [({"tipo": "comando", "cmd": "sudo ls"}, guard.BLOCKED),
                              ({"tipo": "comando", "cmd": "rm x"}, guard.HIGH),
                              ({"tipo": "abrir_app", "app": "brave"}, guard.LOW),
                              ({"tipo": "sistema", "argv": ["x"]}, guard.LOW)]:
            self.assertEqual(guard.classify(action, remote=True)[0], level)


class RemoteFlowTest(TempCase):
    """`remoto.handle` com o pipeline de verdade e IA/executor falsos."""

    def setUp(self):
        super().setUp()
        self.ran = []
        for p in (mock.patch.object(executor, "run", side_effect=lambda a: self.ran.append(a) or ""),
                  mock.patch.object(pipeline, "notify")):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, action_or_none, request="faça algo qualquer"):
        actions = [] if action_or_none is None else [action_or_none]
        plan = {"resposta": "ok", "pergunta": None, "acoes": actions}

        def runner(argv, env, **kwargs):
            self.assertEqual(env[remoto.ENV], "remoto")
            self.assertEqual(argv[2:], ["texto", request])
            with mock.patch.dict(os.environ, {remoto.ENV: env[remoto.ENV]}), \
                    mock.patch.object(agent, "plan_with_fallback", return_value=(plan, "falso")):
                ran = pipeline.text(argv[3])
            return subprocess.CompletedProcess(argv, 0 if ran else 5, "", "")

        return remoto.handle("texto " + request, runner=runner)

    def test_medium_command_waits_for_confirmation_on_pc(self):
        code, body = self.ask({"tipo": "comando", "cmd": "ls ~/Downloads", "descricao": "listar"})
        self.assertEqual((code, body["resultado"], body["fase"]), (remoto.WAITING, "aguardando", "confirmar"))
        self.assertEqual(body["riscos"], ["alto"])
        self.assertIn("remoto", body["motivo"])
        self.assertEqual(self.ran, [])
        self.assertEqual(state.load_pending()["origem"], "remoto")

    def test_high_risk_waits_and_blocks_new_remote_requests(self):
        code, _ = self.ask({"tipo": "comando", "cmd": "rm ~/x", "descricao": "apagar"})
        self.assertEqual(code, remoto.WAITING)
        runner = mock.Mock()
        code, body = remoto.handle("texto outra coisa", runner=runner)
        self.assertEqual((code, body["resultado"]), (remoto.BUSY, "ocupado"))
        runner.assert_not_called()
        self.assertEqual(self.ran, [])

    def test_remote_cannot_confirm_or_cancel_what_waits(self):
        self.ask({"tipo": "comando", "cmd": "rm ~/x", "descricao": "apagar"})
        with mock.patch.dict(os.environ, {remoto.ENV: "remoto"}):
            pipeline.handle_text("sim")
            pipeline.handle_text("cancelar")
            pipeline.confirm()
            pipeline.cancel()
        self.assertEqual(self.ran, [])
        self.assertEqual(state.read()["fase"], "confirmar")
        self.assertIsNotNone(state.load_pending())
        self.assertEqual({r["motivo"] for r in read_log(self.log_path) if r["evento"] == "recusou-remoto"},
                         {"pendente", "confirmar", "cancelar"})

    def test_remote_cancel_without_pending_is_refused_not_executed(self):
        with mock.patch.dict(os.environ, {remoto.ENV: "remoto"}):
            pipeline.handle_text("cancele")
        self.assertEqual(state.read()["fase"], "erro")
        self.assertEqual(self.ran, [])

    def test_local_user_confirms_and_origins_are_logged(self):
        self.ask({"tipo": "comando", "cmd": "rm ~/x", "descricao": "apagar"})
        pipeline.confirm()  # no PC: sem a variável de modo remoto
        self.assertEqual(len(self.ran), 1)
        events = {r["evento"]: r for r in read_log(self.log_path)}
        self.assertEqual(events["pediu-confirmacao"]["origem"], "remoto")
        self.assertEqual((events["confirmado"]["origem"], events["confirmado"]["pedido_origem"]), ("voz", "remoto"))
        self.assertTrue(auditoria.verify()["ok"])

    def test_blocked_by_guard(self):
        code, body = self.ask({"tipo": "comando", "cmd": "sudo reboot", "descricao": "reiniciar"})
        self.assertEqual((code, body["resultado"]), (remoto.BLOCKED, "bloqueado"))
        self.assertEqual(body["riscos"], ["bloqueado"])
        self.assertEqual(self.ran, [])

    def test_low_risk_runs_and_reports_ok(self):
        code, body = self.ask({"tipo": "abrir_app", "app": "brave"})
        self.assertEqual((code, body["ok"], body["fase"]), (remoto.OK, True, "concluido"))
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(body["riscos"], ["baixo"])

    def test_busy_phase_is_reported_not_lost(self):
        state.write(state.THINKING, "pensando", "x")
        runner = mock.Mock()
        code, body = remoto.handle("texto abra o brave", runner=runner)
        self.assertEqual((code, body["resultado"]), (remoto.BUSY, "ocupado"))
        runner.assert_not_called()

    def test_lock_taken_between_check_and_run_is_busy(self):
        with pipeline._Lock() as acquired:
            self.assertTrue(acquired)
            self.assertFalse(pipeline.text("qualquer"))  # antes: descartado em silêncio
            code, body = self.ask(None)
        self.assertEqual((code, body["resultado"]), (remoto.BUSY, "ocupado"))

    def test_no_state_change_means_no_result(self):
        state.write(state.DONE, "antigo", "")
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        code, body = remoto.handle("texto abra", runner=runner)
        self.assertEqual((code, body["resultado"]), (remoto.NO_RESULT, "sem_resultado"))

    def test_timeout_cancels_own_request(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv[2], kwargs["env"].get(remoto.ENV)))
            if argv[2] == "texto":
                raise subprocess.TimeoutExpired(argv, 1)
            return subprocess.CompletedProcess(argv, 0, "", "")

        code, body = remoto.handle("texto abra", runner=runner, timeout=1)
        self.assertEqual((code, body["resultado"]), (remoto.NO_RESULT, "tempo_esgotado"))
        self.assertEqual(calls, [("texto", "remoto"), ("cancelar", None)])

    def test_failure_of_marque_is_reported(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 1, "", "Traceback boom"))
        code, body = remoto.handle("texto abra", runner=runner)
        self.assertEqual((code, body["resultado"]), (remoto.FAIL, "erro"))
        self.assertIn("boom", body["erro"])

    def test_status_is_read_only(self):
        state.write(state.DONE, "Feito", "oi", [{"descricao": "d", "risco": "baixo", "motivo": "m"}])
        runner = mock.Mock()
        code, body = remoto.handle("status", runner=runner)
        self.assertEqual((code, body["fase"], body["mensagem"]), (0, "concluido", "Feito"))
        self.assertNotIn("ouvido", body)
        self.assertNotIn("provedores", body)
        runner.assert_not_called()


class ScriptsTest(unittest.TestCase):
    """Os scripts de verdade, em subprocesso, com todas as pastas em temporárias."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "XDG_RUNTIME_DIR": str(self.tmp / "run"),
                    "XDG_STATE_HOME": str(self.tmp / "state"), "XDG_CONFIG_HOME": str(self.tmp / "cfg"),
                    "MARQUE_LANGUAGE": "pt-BR"}

    def run_script(self, script, *args, **extra):
        return subprocess.run([sys.executable, "-B", str(ROOT / "bin" / script), *args], capture_output=True,
                              text=True, env={**self.env, **extra}, timeout=30, stdin=subprocess.DEVNULL)

    def test_remote_entry_refuses_hostile_input_without_running_it(self):
        marker = self.tmp / "pwned"
        for command in (f"status; touch {marker}", f"texto abra; touch {marker}", f"texto $(touch {marker})",
                        f"sudo touch {marker}", f"texto a\ntouch {marker}", f"touch {marker}"):
            with self.subTest(command=command):
                result = self.run_script("marque-remoto", SSH_ORIGINAL_COMMAND=command)
                self.assertEqual(result.returncode, remoto.USAGE)
                self.assertEqual(json.loads(result.stdout)["resultado"], "uso")
        self.assertFalse(marker.exists())

    def test_remote_entry_without_command_is_refused(self):
        self.assertEqual(self.run_script("marque-remoto").returncode, remoto.USAGE)

    def test_remote_status_runs(self):
        result = self.run_script("marque-remoto", SSH_ORIGINAL_COMMAND="status")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["fase"], "parado")

    def test_texto_exits_5_when_another_request_holds_the_lock(self):
        import fcntl
        runtime = self.tmp / "run" / "marque"
        runtime.mkdir(parents=True, mode=0o700)
        with open(runtime / "pipeline.lock", "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_script("marque", "texto", "abra o terminal")
        self.assertEqual(result.returncode, 5)
        self.assertIn("ocupado", result.stderr)

    def test_auditar_cli(self):
        state_dir = self.tmp / "state" / "marque"
        state_dir.mkdir(parents=True)
        log = state_dir / "historico.jsonl"
        first = {"evento": "a", "anterior": auditoria.GENESIS}
        first["hash"] = auditoria.digest(first)
        log.write_text(json.dumps(first) + "\n")
        result = self.run_script("marque", "auditar")
        self.assertEqual(result.returncode, 0)
        self.assertTrue(json.loads(result.stdout)["ok"])
        log.write_text(json.dumps(dict(first, evento="adulterado")) + "\n")
        result = self.run_script("marque", "auditar")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["quebra"]["linha"], 1)
        log.unlink()
        self.assertEqual(self.run_script("marque", "auditar").returncode, 2)

    def test_auditar_is_read_only(self):
        state_dir = self.tmp / "state" / "marque"
        state_dir.mkdir(parents=True)
        log = state_dir / "historico.jsonl"
        log.write_text('{"evento":"velho"}\n')
        before = (log.read_bytes(), log.stat().st_mtime_ns)
        self.run_script("marque", "auditar")
        self.assertEqual((log.read_bytes(), log.stat().st_mtime_ns), before)

    def test_help_lists_new_commands(self):
        out = self.run_script("marque", "--help").stdout
        self.assertIn("marque openbot", out)
        self.assertIn("marque auditar", out)


class CredentialsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "openbot.env"
        self.write(f"OPENBOT_WEBHOOK_URL=https://exemplo.invalid/hook\nOPENBOT_WEBHOOK_SECRET={SECRET}\n")

    def write(self, text, mode=0o600):
        self.path.unlink(missing_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, mode)
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.chmod(self.path, mode)

    def refused(self, fragment=None):
        with self.assertRaises(openbot.OpenbotError) as ctx:
            openbot.load_credentials(self.path)
        self.assertEqual(ctx.exception.code, openbot.CONFIG)
        self.assertNotIn(SECRET, str(ctx.exception))
        if fragment:
            self.assertIn(fragment, str(ctx.exception))

    def test_good_file(self):
        self.assertEqual(openbot.load_credentials(self.path), ("https://exemplo.invalid/hook", SECRET))
        self.write(f'# comentário\nexport OPENBOT_WEBHOOK_URL="https://exemplo.invalid/h"\nOPENBOT_WEBHOOK_SECRET=\'{SECRET}\'\n', 0o400)
        self.assertEqual(openbot.load_credentials(self.path), ("https://exemplo.invalid/h", SECRET))

    def test_symlink_is_refused(self):
        real = self.tmp / "real.env"
        real.write_text(self.path.read_text())
        real.chmod(0o600)
        self.path.unlink()
        self.path.symlink_to(real)
        self.refused("link simbólico")

    def test_loose_modes_are_refused(self):
        for mode in (0o644, 0o640, 0o604, 0o660, 0o700, 0o666):
            with self.subTest(mode=oct(mode)):
                self.path.chmod(mode)
                self.refused("chmod 600")

    def test_other_owner_is_refused(self):
        with mock.patch.object(openbot.os, "getuid", return_value=os.getuid() + 1):
            self.refused("seu usuário")

    def test_writable_directory_is_refused(self):
        self.tmp.chmod(0o777)
        try:
            self.refused("pasta")
        finally:
            self.tmp.chmod(0o700)

    def test_inside_git_repository_is_refused(self):
        (self.tmp / ".git").mkdir()
        self.refused("repositório")

    def test_missing_directory_and_special_files(self):
        with self.assertRaises(openbot.OpenbotError):
            openbot.load_credentials(self.tmp / "nao-existe.env")
        with self.assertRaises(openbot.OpenbotError):
            openbot.load_credentials(self.tmp)  # diretório, não arquivo

    def test_bad_content_never_echoes_the_line(self):
        self.write(f"OPENBOT_WEBHOOK_URL=https://x.invalid\n{SECRET}\n")
        self.refused("linha 2")
        self.write("OPENBOT_WEBHOOK_URL=https://x.invalid\n")
        self.refused("faltam")

    def test_url_rules(self):
        for url in ("http://exemplo.invalid/h", "ftp://x.invalid/h", "https://user:pw@x.invalid/h", "https:///h", "x"):
            with self.subTest(url=url):
                self.write(f"OPENBOT_WEBHOOK_URL={url}\nOPENBOT_WEBHOOK_SECRET={SECRET}\n")
                self.refused()
        self.write(f"OPENBOT_WEBHOOK_URL=http://127.0.0.1:9/h\nOPENBOT_WEBHOOK_SECRET={SECRET}\n")
        self.assertEqual(openbot.load_credentials(self.path)[0], "http://127.0.0.1:9/h")

    def test_default_path_is_in_config_dir_and_overridable(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(openbot.ENV_PATH, None)
            self.assertEqual(openbot.env_path(), paths.CONFIG_DIR / "openbot.env")
        with mock.patch.dict(os.environ, {openbot.ENV_PATH: "/tmp/outro.env"}):
            self.assertEqual(openbot.env_path(), Path("/tmp/outro.env"))


class FakeWebhook:
    """Servidor local que grava o que recebe e responde com o status escolhido."""

    def __init__(self, status=202, headers=None, delay=0):
        self.status, self.extra, self.delay, self.requests = status, headers or {}, delay, []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(length)})
                time.sleep(outer.delay)
                self.send_response(outer.status)
                for key, value in outer.extra.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hooks/exemplo"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class OpenbotSendTest(TempCase):
    def hook(self, **kwargs):
        webhook = FakeWebhook(**kwargs)
        self.addCleanup(webhook.close)
        return webhook

    def test_signed_request_is_exactly_what_the_webhook_expects(self):
        hook = self.hook()
        status, delivery = openbot.send("abra o terminal e diga olá ✓", (hook.url, SECRET))
        self.assertEqual(status, 202)
        request = hook.requests[0]
        headers = {k.lower(): v for k, v in request["headers"].items()}
        self.assertEqual(request["path"], "/hooks/exemplo")
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["x-openbot-delivery-id"], delivery)
        self.assertRegex(delivery, r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,255}$")
        self.assertLess(abs(int(headers["x-openbot-timestamp"]) - time.time()), 5)
        expected = hmac.new(SECRET.encode(), f"{headers['x-openbot-timestamp']}.{delivery}.".encode() + request["body"],
                            hashlib.sha256).hexdigest()
        self.assertEqual(headers["x-openbot-signature"], "sha256=" + expected)
        body = json.loads(request["body"])
        self.assertEqual(body["data"], {"payload": "abra o terminal e diga olá ✓"})
        self.assertIsInstance(body["type"], str)
        self.assertRegex(body["occurredAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertNotIn(SECRET.encode(), request["body"])
        self.assertNotIn(SECRET, json.dumps(headers))

    def test_wrong_secret_would_not_verify_and_delivery_ids_are_unique(self):
        hook = self.hook()
        ids = {openbot.send("a", (hook.url, SECRET))[1] for _ in range(5)}
        self.assertEqual(len(ids), 5)
        request = hook.requests[0]
        headers = {k.lower(): v for k, v in request["headers"].items()}
        wrong = hmac.new(b"outro", f"{headers['x-openbot-timestamp']}.{headers['x-openbot-delivery-id']}.".encode()
                         + request["body"], hashlib.sha256).hexdigest()
        self.assertNotEqual(headers["x-openbot-signature"], "sha256=" + wrong)

    def test_status_codes(self):
        self.assertEqual(openbot.send("a", (self.hook(status=200).url, SECRET))[0], 200)
        for status in (400, 401, 404, 413, 503, 500, 307):
            with self.subTest(status=status):
                hook = self.hook(status=status, headers={"Location": "http://127.0.0.1:9/x"})
                with self.assertRaises(openbot.OpenbotError) as ctx:
                    openbot.send("a", (hook.url, SECRET))
                self.assertEqual(ctx.exception.code, openbot.FAIL)
                self.assertIn(str(status), str(ctx.exception))
                self.assertNotIn(SECRET, str(ctx.exception))
                self.assertNotIn(hook.url, str(ctx.exception))

    def test_redirect_is_not_followed(self):
        target = self.hook()
        redirect = self.hook(status=307, headers={"Location": target.url})
        with self.assertRaises(openbot.OpenbotError):
            openbot.send("a", (redirect.url, SECRET))
        self.assertEqual(target.requests, [])

    def test_network_failure_and_timeout_are_clear_and_clean(self):
        free = FakeWebhook()
        dead_url = free.url
        free.close()
        with self.assertRaises(openbot.OpenbotError) as ctx:
            openbot.send("a", (dead_url, SECRET))
        self.assertIn("rede", str(ctx.exception))
        self.assertNotIn("127.0.0.1", str(ctx.exception))
        slow = self.hook(delay=1.5)
        with self.assertRaises(openbot.OpenbotError) as ctx:
            openbot.send("a", (slow.url, SECRET), timeout=0.3)
        self.assertNotIn(SECRET, str(ctx.exception))

    def test_empty_and_oversized_task_never_reach_the_network(self):
        hook = self.hook()
        for task in ("", "   ", "x" * (openbot.MAX_BODY + 1)):
            with self.assertRaises(openbot.OpenbotError) as ctx:
                openbot.send(task, (hook.url, SECRET))
            self.assertEqual(ctx.exception.code, openbot.CONFIG)
        self.assertEqual(hook.requests, [])


class OpenbotCommandTest(TempCase):
    def setUp(self):
        super().setUp()
        self.env_file = self.tmp / "openbot.env"
        self.hook = FakeWebhook()
        self.addCleanup(self.hook.close)
        self.write(self.hook.url)
        patcher = mock.patch.dict(os.environ, {openbot.ENV_PATH: str(self.env_file)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, url, mode=0o600):
        self.env_file.unlink(missing_ok=True)
        fd = os.open(self.env_file, os.O_WRONLY | os.O_CREAT, mode)
        with os.fdopen(fd, "w") as handle:
            handle.write(f"OPENBOT_WEBHOOK_URL={url}\nOPENBOT_WEBHOOK_SECRET={SECRET}\n")
        os.chmod(self.env_file, mode)

    def run_cli(self, *args):
        from io import StringIO
        out, err = StringIO(), StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = openbot.run(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_success_sends_and_audits_without_secrets(self):
        code, out, err = self.run_cli("rode", "os", "testes")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"marque-[0-9a-f]{32}")
        self.assertEqual(json.loads(self.hook.requests[0]["body"])["data"]["payload"], "rode os testes")
        raw = self.log_path.read_text()
        self.assertNotIn(SECRET, raw)
        self.assertNotIn(self.hook.url, raw)
        self.assertNotIn("rode os testes", raw)
        self.assertEqual(read_log(self.log_path)[0]["evento"], "openbot-enviou")
        self.assertTrue(auditoria.verify()["ok"])

    def test_failures_exit_nonzero_without_leaking(self):
        for status, expected in ((401, openbot.FAIL), (503, openbot.FAIL)):
            self.hook.status = status
            code, out, err = self.run_cli("tarefa")
            self.assertEqual((code, out), (expected, ""))
            self.assertIn(str(status), err)
            self.assertNotIn(SECRET, err + out)
        self.assertNotIn(SECRET, self.log_path.read_text())
        self.assertEqual({r["evento"] for r in read_log(self.log_path)}, {"openbot-falhou"})

    def test_bad_permissions_exit_2_and_send_nothing(self):
        self.write(self.hook.url, 0o644)
        code, out, err = self.run_cli("tarefa")
        self.assertEqual((code, out), (openbot.CONFIG, ""))
        self.assertIn("chmod 600", err)
        self.assertNotIn(SECRET, err)
        self.assertEqual(self.hook.requests, [])

    def test_usage_without_task(self):
        code, _, err = self.run_cli()
        self.assertEqual(code, openbot.CONFIG)
        self.assertIn("uso:", err)

    def test_secret_is_not_in_argv_or_process_environment_of_cli(self):
        """O comando só recebe a tarefa; a URL e o segredo vêm do arquivo."""
        self.assertNotIn(SECRET, " ".join(sys.argv))
        self.assertNotIn(SECRET, "".join(os.environ.values()))


if __name__ == "__main__":
    unittest.main()
