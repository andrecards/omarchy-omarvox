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

from marque import agent, ambiente, auditoria, executor, guard, openbot, paths, pipeline, remoto, state  # noqa: E402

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
            "texto abra\tx", "texto abra\u202ex", "texto " + "a" * (remoto.MAX_REQUEST + 1),
            "texto abra && id", "texto abra & id", "texto (id)", "texto {id,ls}", "texto ls *", "texto a)b",
            "texto " + "😀" * 300,  # 300 caracteres, mas 1200 bytes
            "sudo reboot", "sudo texto x", "confirmar", "cancelar", "ouvir", "config", "bash -c id",
            "'status'", '"texto" x', "TEXTO x", "texto;id", "texto\tx", "-h", "../bin/marque texto x",
            "statusx", "textox abra", "/bin/sh", "eval texto x", "env X=1 status",
        ]
        for command in hostile:
            with self.subTest(command=command), self.assertRaises(remoto.Refused):
                remoto.parse(command)

    def test_natural_punctuation_is_kept_and_limits_are_by_chars_and_bytes(self):
        self.assertEqual(remoto.parse("texto que horas são?")[1], "que horas são?")
        self.assertEqual(remoto.parse("texto abra o brave!")[1], "abra o brave!")
        self.assertEqual(remoto.parse("texto " + "ã" * 400)[1], "ã" * 400)  # 800 bytes: cabe
        self.assertEqual(remoto.parse("texto " + "a" * remoto.MAX_REQUEST)[1], "a" * remoto.MAX_REQUEST)
        with self.assertRaises(remoto.Refused):  # 3 bytes por caractere: passa em caracteres, falha em bytes
            remoto.parse("texto " + "€" * 400)

    def test_readmes_list_exactly_the_forbidden_characters_and_the_limits(self):
        listed = " ".join(sorted(remoto.FORBIDDEN))
        for name in ("README.md", "README.pt-BR.md"):
            text = (ROOT / name).read_text()
            self.assertIn(listed, text, name)
            self.assertIn(str(remoto.MAX_OUTPUT), text, name)
            self.assertIn(str(remoto.MAX_REQUEST_BYTES), text, name)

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

    def test_abrir_url_needs_confirmation_only_when_remote(self):
        url = {"tipo": "abrir_url", "url": "https://exemplo.com/a?b=1"}
        self.assertEqual(guard.classify(url)[0], guard.LOW)
        self.assertEqual(guard.classify(url, remote=True)[0], guard.HIGH)
        bad = {"tipo": "abrir_url", "url": "file:///etc/passwd"}
        self.assertEqual(guard.classify(bad, remote=True)[0], guard.BLOCKED)

    def test_low_app_and_system_stay_low_in_both_modes(self):
        for action in ({"tipo": "abrir_app", "app": "brave"}, {"tipo": "sistema", "argv": ["x"]}):
            for remote in (False, True):
                self.assertEqual(guard.classify(action, remote=remote)[0], guard.LOW)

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

    def ask(self, action_or_none, request="faça algo qualquer", plan_kwargs=None, **overrides):
        actions = [] if action_or_none is None else [action_or_none]
        plan = {"resposta": "ok", "pergunta": None, "acoes": actions, **overrides}
        plan_kwargs = plan_kwargs or {"return_value": (plan, "falso")}

        def runner(argv, env, **kwargs):
            self.assertEqual(env[remoto.ENV], "remoto")
            self.assertEqual(argv[1:4], ["-I", str(remoto.MARQUE_BIN), "texto"])
            self.assertEqual(argv[4], request)
            with mock.patch.dict(os.environ, {remoto.ENV: env[remoto.ENV]}), \
                    mock.patch.object(agent, "plan_with_fallback", **plan_kwargs):
                code = pipeline.text(argv[4])
            return subprocess.CompletedProcess(argv, code, "", "")

        return remoto.handle("texto " + request, runner=runner)

    def test_medium_command_waits_for_confirmation_on_pc(self):
        code, body = self.ask({"tipo": "comando", "cmd": "ls ~/Downloads", "descricao": "listar"})
        self.assertEqual((code, body["resultado"], body["fase"]), (remoto.WAITING, "aguardando", "confirmar"))
        self.assertEqual(body["riscos"], ["alto"])
        self.assertIn("remoto", body["motivo"])
        self.assertEqual(self.ran, [])
        self.assertEqual(state.load_pending()["origem"], "remoto")

    def test_pending_confirmation_makes_new_remote_request_exit_6_without_touching_it(self):
        code, _ = self.ask({"tipo": "comando", "cmd": "rm ~/x", "descricao": "apagar"})
        self.assertEqual(code, remoto.WAITING)
        code, body = self.ask(None, request="outra coisa")
        self.assertEqual((code, body["resultado"], body["fase"]), (remoto.NO_RESULT, "sem_resultado", "confirmar"))
        self.assertIn("modo remoto", body["erro"])
        self.assertEqual(self.ran, [])
        self.assertIsNotNone(state.load_pending())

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

    def test_no_state_precheck_the_child_decides(self):
        state.write(state.THINKING, "pensando", "x")  # antes isto virava "ocupado" por um pré-check não atômico
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        code, _ = remoto.handle("texto abra o brave", runner=runner)
        runner.assert_called_once()
        self.assertEqual(code, remoto.OK)

    def test_lock_taken_between_check_and_run_is_busy(self):
        with pipeline._Lock() as acquired:
            self.assertTrue(acquired)
            self.assertEqual(pipeline.text("qualquer"), remoto.BUSY)  # antes: descartado em silêncio
            code, body = self.ask(None)
        self.assertEqual((code, body["resultado"]), (remoto.BUSY, "ocupado"))

    def test_exit_code_comes_from_the_child_for_every_value(self):
        expected = {0: (0, "ok"), 1: (1, "erro"), 3: (3, "aguardando"), 4: (4, "bloqueado"), 5: (5, "ocupado"),
                    6: (6, "sem_resultado"), 2: (1, "erro"), 7: (1, "erro"), 139: (1, "erro")}
        for rc, want in expected.items():
            with self.subTest(rc=rc):
                runner = mock.Mock(return_value=subprocess.CompletedProcess([], rc, "", ""))
                code, body = remoto.handle("texto abra", runner=runner)
                self.assertEqual((code, body["resultado"]), want)

    def test_unexpected_child_failure_shows_stderr_tail(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 7, "", "falha x"))
        code, body = remoto.handle("texto abra", runner=runner)
        self.assertEqual(code, remoto.FAIL)
        self.assertIn("falha x", body["erro"])

    def test_timeout_cancels_own_request(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv[3], kwargs["env"].get(remoto.ENV)))
            if argv[3] == "texto":
                raise subprocess.TimeoutExpired(argv, 1)
            return subprocess.CompletedProcess(argv, 0, "", "")

        code, body = remoto.handle("texto abra", runner=runner, timeout=1)
        self.assertEqual((code, body["resultado"]), (remoto.NO_RESULT, "tempo_esgotado"))
        self.assertEqual(calls, [("texto", "remoto"), ("cancelar", None)])

    def test_runner_oserror_is_reported_not_raised(self):
        code, body = remoto.handle("texto abra", runner=mock.Mock(side_effect=FileNotFoundError("x")))
        self.assertEqual((code, body["resultado"]), (remoto.FAIL, "erro"))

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
            self.refused()  # a pasta (conferida primeiro) e o arquivo são "de outro dono"

    def test_symlinked_folder_is_refused(self):
        real = self.tmp / "real"
        real.mkdir(mode=0o700)
        (real / "openbot.env").write_text(self.path.read_text())
        (real / "openbot.env").chmod(0o600)
        link = self.tmp / "link"
        link.symlink_to(real)
        with self.assertRaises(openbot.OpenbotError) as ctx:
            openbot.load_credentials(link / "openbot.env")
        self.assertIn("link simbólico", str(ctx.exception))
        self.assertEqual(ctx.exception.code, openbot.CONFIG)

    def test_hardlink_is_refused(self):
        os.link(self.path, self.tmp / "copia.env")
        self.refused("hardlink")

    def test_mode_message_gives_the_exact_fix_and_changes_nothing(self):
        self.path.chmod(0o644)
        with self.assertRaises(openbot.OpenbotError) as ctx:
            openbot.load_credentials(self.path)
        self.assertIn(f"chmod 600 {self.path}", str(ctx.exception))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)  # não corrige em silêncio

    def test_file_symlink_is_refused_even_when_target_is_fine(self):
        real = self.tmp / "alvo.env"
        real.write_text(self.path.read_text())
        real.chmod(0o600)
        self.path.unlink()
        self.path.symlink_to(real)
        self.refused("link simbólico")

    def test_git_environment_variables_count_as_repository(self):
        elsewhere = Path(tempfile.mkdtemp())
        for env in ({"GIT_WORK_TREE": str(self.tmp)}, {"GIT_DIR": str(self.tmp)},
                    {"GIT_DIR": str(elsewhere / "x.git"), "GIT_WORK_TREE": str(self.tmp.parent)}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.refused("repositório")
        with mock.patch.dict(os.environ, {"GIT_WORK_TREE": str(elsewhere), "GIT_DIR": str(elsewhere / ".git")}):
            self.assertEqual(openbot.load_credentials(self.path)[1], SECRET)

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


class ChildEnvTest(unittest.TestCase):
    HOSTILE = {"LD_PRELOAD": "/tmp/x.so", "LD_LIBRARY_PATH": "/tmp", "PYTHONPATH": "/tmp/evil",
               "PYTHONSTARTUP": "/tmp/x.py", "PYTHONHOME": "/tmp", "BASH_ENV": "/tmp/x.sh", "ENV": "/tmp/x.sh",
               "IFS": "x", "GIT_DIR": "/tmp/g", "GIT_WORK_TREE": "/tmp", "XDG_STATE_HOME": "/tmp/s",
               "XDG_CONFIG_HOME": "/tmp/c", "SSH_ORIGINAL_COMMAND": "texto x", "MARQUE_ORIGEM": "voz",
               "EDITOR": "/tmp/x", "PATH": "/tmp/evilbin:/usr/bin"}
    ALLOWED = {"HOME", "USER", "LOGNAME", "PATH", "LANG", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
               "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "MARQUE_ORIGEM"}

    def test_child_env_is_an_allowlist(self):
        with mock.patch.dict(os.environ, self.HOSTILE):
            env = ambiente.child_env()
        self.assertFalse(set(env) - self.ALLOWED - {k for k in env if k.startswith("LC_")}, set(env))
        self.assertNotIn("/tmp/evilbin", env["PATH"])
        self.assertTrue(env["PATH"].endswith("/usr/local/bin:/usr/bin:/bin"))

    def test_locale_values_are_validated(self):
        env = ambiente.child_env({"LANG": "pt_BR.UTF-8", "LC_ALL": "x;rm -rf ~", "LC_TIME": "en_US.UTF-8",
                                  "WAYLAND_DISPLAY": "wayland-1", "HYPRLAND_INSTANCE_SIGNATURE": "a b;c"})
        self.assertEqual((env["LANG"], env["LC_TIME"], env["WAYLAND_DISPLAY"]), ("pt_BR.UTF-8", "en_US.UTF-8", "wayland-1"))
        self.assertNotIn("LC_ALL", env)
        self.assertNotIn("HYPRLAND_INSTANCE_SIGNATURE", env)

    def test_hostile_environment_never_reaches_the_child(self):
        tmp = Path(tempfile.mkdtemp())
        out = tmp / "env.json"
        fake = tmp / "fake_marque.py"
        fake.write_text("import json, os, sys\nopen(%r, 'w').write(json.dumps({'env': dict(os.environ),"
                        " 'isolated': sys.flags.isolated, 'argv': sys.argv[1:]}))\n" % str(out))
        with mock.patch.dict(os.environ, self.HOSTILE):
            code, _ = remoto.handle("texto abra o brave", marque_bin=fake, runner=subprocess.run)
        got = json.loads(out.read_text())
        self.assertEqual(code, remoto.OK)
        self.assertEqual(got["argv"], ["texto", "abra o brave"])
        self.assertEqual(got["isolated"], 1)  # python -I: ignora PYTHON* e o site do usuário
        self.assertEqual(got["env"]["MARQUE_ORIGEM"], "remoto")
        extra = set(got["env"]) - self.ALLOWED
        self.assertFalse({k for k in extra if not k.startswith("LC_")}, extra)
        for bad in ("LD_PRELOAD", "PYTHONPATH", "PYTHONSTARTUP", "BASH_ENV", "ENV", "IFS", "GIT_DIR", "XDG_STATE_HOME"):
            self.assertNotIn(bad, got["env"])

    def test_real_entry_script_ignores_hostile_pythonpath(self):
        tmp = Path(tempfile.mkdtemp())
        evil, marker = tmp / "evil", tmp / "pwned"
        evil.mkdir()
        (evil / "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")  # `import json` do atacante
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "PYTHONPATH": str(evil), "SSH_ORIGINAL_COMMAND": "status",
               "XDG_RUNTIME_DIR": str(tmp / "run"), "XDG_STATE_HOME": str(tmp / "st"), "MARQUE_LANGUAGE": "pt-BR"}
        result = subprocess.run([str(ROOT / "bin" / "marque-remoto")], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(marker.exists())

    def test_runtime_dir_validation(self):
        base = Path(tempfile.mkdtemp())
        good = base / "g"
        good.mkdir(mode=0o700)
        good.chmod(0o700)
        loose = base / "l"
        loose.mkdir()
        loose.chmod(0o755)
        link = base / "ln"
        link.symlink_to(good)
        plain = base / "f"
        plain.write_text("x")
        self.assertTrue(ambiente.runtime_dir_ok(good))
        for bad in (loose, link, plain, base / "nao-existe", "relativo", None):
            self.assertFalse(ambiente.runtime_dir_ok(bad), bad)
        with mock.patch.object(ambiente.os, "getuid", return_value=os.getuid() + 1):
            self.assertFalse(ambiente.runtime_dir_ok(good))

    def test_bus_socket_must_live_inside_the_validated_runtime(self):
        import socket
        runtime = Path(tempfile.mkdtemp())
        runtime.chmod(0o700)
        outside = Path(tempfile.mkdtemp())
        servers = []
        try:
            for where in (runtime / "bus", outside / "bus"):
                server = socket.socket(socket.AF_UNIX)
                server.bind(str(where))
                servers.append(server)
            (runtime / "atalho").symlink_to(outside / "bus")  # link de dentro para fora
            (runtime / "comum").write_text("x")
            inside = f"unix:path={runtime}/bus"
            self.assertEqual(ambiente.bus_address(str(runtime), {"DBUS_SESSION_BUS_ADDRESS": inside}), inside)
            self.assertEqual(ambiente.bus_address(str(runtime), {}), inside)  # padrão <runtime>/bus
            for bad in (f"unix:path={outside}/bus", f"unix:path={runtime}/atalho", f"unix:path={runtime}/comum",
                        f"unix:path={runtime}/../{outside.name}/bus", "unix:abstract=/tmp/x", "tcp:host=x,port=1", "lixo"):
                with self.subTest(bad=bad):
                    self.assertIsNone(ambiente.bus_address(str(runtime), {"DBUS_SESSION_BUS_ADDRESS": bad}))
        finally:
            [server.close() for server in servers]

    def test_invalid_runtime_is_ignored_without_failing(self):
        loose = Path(tempfile.mkdtemp())
        loose.chmod(0o755)
        env = ambiente.child_env({"XDG_RUNTIME_DIR": str(loose), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={loose}/bus"})
        self.assertNotIn("XDG_RUNTIME_DIR", env)
        self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", env)
        self.assertIn("HOME", env)

    def test_sanitize_current_drops_invalid_runtime_only(self):
        loose = Path(tempfile.mkdtemp())
        loose.chmod(0o755)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(loose), "DBUS_SESSION_BUS_ADDRESS": "unix:path=/x"}):
            ambiente.sanitize_current()
            self.assertNotIn("XDG_RUNTIME_DIR", os.environ)
            self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", os.environ)
        good = Path(tempfile.mkdtemp())
        good.chmod(0o700)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(good)}):
            ambiente.sanitize_current()
            self.assertEqual(os.environ["XDG_RUNTIME_DIR"], str(good))


class LockTest(TempCase):
    def test_loser_does_not_delete_owners_pid_or_lock(self):
        with pipeline._Lock() as owner:
            self.assertTrue(owner)
            owner_pid = paths.PIPELINE_PID.read_text()
            with pipeline._Lock() as loser:
                self.assertFalse(loser)
            self.assertEqual(paths.PIPELINE_PID.read_text(), owner_pid)
            with pipeline._Lock() as again:  # o dono ainda segura o lock
                self.assertFalse(again)
        self.assertFalse(paths.PIPELINE_PID.exists())  # só o dono apaga, ao sair
        with pipeline._Lock() as free:
            self.assertTrue(free)

    def test_two_real_processes(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "run"
        run.mkdir(mode=0o700)
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "XDG_RUNTIME_DIR": str(run),
               "XDG_STATE_HOME": str(tmp / "st"), "XDG_CONFIG_HOME": str(tmp / "cfg"), "MARQUE_LANGUAGE": "pt-BR"}
        holder = subprocess.Popen(
            [sys.executable, "-I", "-c",
             f"import sys; sys.path.insert(0, {str(ROOT)!r}); from marque import pipeline\n"
             "with pipeline._Lock() as got:\n print('ok' if got else 'no', flush=True); sys.stdin.read()\n"],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "ok")
            pid_file = run / "marque" / "pipeline.pid"
            self.assertEqual(pid_file.read_text(), str(holder.pid))
            loser = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "marque"), "texto", "abra o terminal"],
                                   env=env, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            self.assertEqual(loser.returncode, remoto.BUSY)
            self.assertEqual(pid_file.read_text(), str(holder.pid))  # perdedor não apagou o pid do dono
        finally:
            holder.stdin.close()
            holder.wait(timeout=10)
            holder.stdout.close()
        self.assertFalse((run / "marque" / "pipeline.pid").exists())


class ExitCodeTest(TempCase):
    """Cada caminho de saída de `pipeline.text`, com o código explícito."""

    def setUp(self):
        super().setUp()
        self.ran = []
        for p in (mock.patch.object(executor, "run", side_effect=lambda a: self.ran.append(a) or ""),
                  mock.patch.object(pipeline, "notify")):
            p.start()
            self.addCleanup(p.stop)

    def text(self, request="faça algo qualquer", remote=False, **plan_kwargs):
        env = {remoto.ENV: "remoto"} if remote else {}
        with mock.patch.dict(os.environ, env), mock.patch.object(agent, "plan_with_fallback", **plan_kwargs):
            return pipeline.text(request)

    def plan(self, *actions, **extra):
        return {"return_value": ({"resposta": "ok", "pergunta": None, "acoes": list(actions), **extra}, "falso")}

    def test_each_outcome(self):
        cmd = lambda c: {"tipo": "comando", "cmd": c, "descricao": c}  # noqa: E731
        self.assertEqual(self.text(**self.plan({"tipo": "abrir_app", "app": "x"})), remoto.OK)
        self.assertEqual(self.text(**self.plan()), remoto.OK)  # sem ações: nada a fazer
        self.assertEqual(self.text(**self.plan(cmd("sudo reboot"))), remoto.BLOCKED)
        self.assertEqual(self.text(**self.plan({"tipo": "abrir_app", "app": "x"}, cmd("sudo ls"))), remoto.BLOCKED)
        self.assertEqual(self.text(**self.plan({"tipo": "abrir_url", "url": "file:///etc/passwd"})), remoto.BLOCKED)
        self.assertEqual(self.text(**self.plan(cmd("rm ~/x"))), remoto.WAITING)
        state.clear_pending()
        asking = {"return_value": ({"resposta": "", "pergunta": "Qual pasta?", "acoes": []}, "falso")}
        self.assertEqual(self.text(**asking), remoto.WAITING)
        state.clear_pending()
        self.assertEqual(self.text(side_effect=agent.AgentError("IA caiu")), remoto.FAIL)
        self.assertEqual(self.text(""), remoto.FAIL)  # nada entendido
        self.assertEqual(state.read()["fase"], "erro")

    def test_executor_failure_is_1(self):
        with mock.patch.object(executor, "run", side_effect=executor.ExecError("quebrou")):
            self.assertEqual(self.text(**self.plan({"tipo": "comando", "cmd": "ls", "descricao": "ls"})), remoto.FAIL)

    def test_remote_refusals_are_6_explicitly(self):
        self.assertEqual(self.text(remote=True, **self.plan({"tipo": "comando", "cmd": "rm ~/x", "descricao": "x"})),
                         remoto.WAITING)
        self.assertEqual(self.text("outra coisa", remote=True, **self.plan()), remoto.NO_RESULT)  # há pendência
        state.clear_pending()
        self.assertEqual(self.text("cancele", remote=True, **self.plan()), remoto.NO_RESULT)
        with mock.patch.object(pipeline.audio, "recorder_pid", return_value=123):  # gravando no PC
            self.assertEqual(self.text("abra", remote=True, **self.plan()), remoto.NO_RESULT)

    def test_remote_medium_and_url_wait_instead_of_running(self):
        self.assertEqual(self.text(remote=True, **self.plan({"tipo": "comando", "cmd": "ls", "descricao": "ls"})),
                         remoto.WAITING)
        state.clear_pending()
        self.assertEqual(self.text(remote=True, **self.plan({"tipo": "abrir_url", "url": "https://a.com"})), remoto.WAITING)
        self.assertEqual(self.ran, [])

    def test_confirm_and_cancel_return_codes(self):
        self.text(**self.plan({"tipo": "comando", "cmd": "rm ~/x", "descricao": "x"}))
        self.assertEqual(pipeline.confirm(), remoto.OK)
        self.assertEqual(pipeline.cancel(), remoto.OK)

    def test_help_documents_the_exit_codes(self):
        out = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "marque"), "--help"], capture_output=True,
                             text=True, timeout=30).stdout
        for fragment in ("Códigos de saída", "4 bloqueado pelo guard", "5 ocupado", "6 recusado pelo modo remoto"):
            self.assertIn(fragment, out)
        remote_help = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "marque-remoto"), "--help"],
                                     capture_output=True, text=True, timeout=30).stdout
        self.assertIn("6 sem resultado", remote_help.replace("\n", " "))


class AuditHardeningTest(TempCase):
    def test_existing_loose_file_is_tightened_and_appends_are_synced(self):
        self.log_path.write_text('{"evento":"velho"}\n')
        self.log_path.chmod(0o644)
        with mock.patch.object(auditoria.os, "fsync", wraps=os.fsync) as fsync:
            auditoria.append({"evento": "novo"})
            auditoria.append({"evento": "novo2"})
        self.assertEqual(self.log_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(fsync.call_count, 2)
        self.assertTrue(auditoria.verify()["ok"])

    def test_reads_during_concurrent_appends_never_see_half_a_line(self):
        stop = threading.Event()

        def writer():
            n = 0
            while not stop.is_set():
                auditoria.append({"evento": "x", "n": n, "enchimento": "y" * 3000})
                n += 1

        auditoria.append({"evento": "primeiro"})
        thread = threading.Thread(target=writer)
        thread.start()
        try:
            for _ in range(40):
                result = auditoria.verify()
                self.assertTrue(result["ok"], result["quebra"])
        finally:
            stop.set()
            thread.join()
        self.assertTrue(auditoria.verify()["ok"])

    def make(self, count=5):
        for n in range(count):
            auditoria.append({"evento": f"e{n}"})
        return auditoria.anchor(auditoria.verify())

    def test_anchor_detects_truncation_that_plain_verify_misses(self):
        anchor = self.make(5)
        self.assertRegex(anchor, r"^5:[0-9a-f]{64}$")
        self.assertTrue(auditoria.verify(expected_anchor=anchor)["ok"])
        lines = self.log_path.read_text().splitlines()
        self.log_path.write_text("\n".join(lines[:3]) + "\n")  # cortou o fim
        self.assertTrue(auditoria.verify()["ok"])  # a cadeia restante é válida...
        result = auditoria.verify(expected_anchor=anchor)  # ...mas a âncora acusa
        self.assertFalse(result["ok"])
        self.assertIn("cortado", result["quebra"]["motivo"])

    def test_anchor_detects_rewritten_history_and_grows_with_appends(self):
        anchor = self.make(3)
        auditoria.append({"evento": "depois"})
        self.assertTrue(auditoria.verify(expected_anchor=anchor)["ok"])  # crescer é normal
        lines = [json.loads(line) for line in self.log_path.read_text().splitlines()]
        lines[1]["evento"] = "reescrito"
        previous = lines[0]["hash"]
        for record in lines[1:]:  # quem escreve no arquivo refaz a cadeia inteira...
            record["anterior"] = previous
            record["hash"] = auditoria.digest(record)
            previous = record["hash"]
        self.log_path.write_text("".join(json.dumps(r) + "\n" for r in lines))
        self.assertTrue(auditoria.verify()["ok"])
        self.assertFalse(auditoria.verify(expected_anchor=anchor)["ok"])  # ...e a âncora externa denuncia

    def test_invalid_anchor_is_rejected(self):
        self.make(1)
        for bad in ("", "x", "1:abc", "a:" + "0" * 64, "1:" + "G" * 64):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                auditoria.verify(expected_anchor=bad)

    def test_empty_log_anchor(self):
        self.log_path.write_text("")
        anchor = auditoria.anchor(auditoria.verify())
        self.assertEqual(anchor, "0:" + auditoria.GENESIS)
        self.assertTrue(auditoria.verify(expected_anchor=anchor)["ok"])


class AuditCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "XDG_RUNTIME_DIR": str(self.tmp / "run"),
                    "XDG_STATE_HOME": str(self.tmp / "state"), "XDG_CONFIG_HOME": str(self.tmp / "cfg"),
                    "MARQUE_LANGUAGE": "pt-BR"}
        (self.tmp / "state" / "marque").mkdir(parents=True)
        self.log = self.tmp / "state" / "marque" / "historico.jsonl"
        previous = auditoria.GENESIS
        lines = []
        for n in range(4):
            record = {"evento": f"e{n}", "anterior": previous}
            record["hash"] = previous = auditoria.digest(record)
            lines.append(json.dumps(record))
        self.lines = lines
        self.log.write_text("\n".join(lines) + "\n")

    def marque(self, *args):
        return subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "marque"), "auditar", *args], env=self.env,
                              capture_output=True, text=True, timeout=30)

    def test_anchor_flow(self):
        shown = self.marque("--ancora")
        self.assertEqual(shown.returncode, 0)
        anchor = shown.stdout.strip()
        self.assertRegex(anchor, r"^4:[0-9a-f]{64}$")
        self.assertEqual(self.marque("--ancora", anchor).returncode, 0)
        self.log.write_text("\n".join(self.lines[:2]) + "\n")
        self.assertEqual(self.marque().returncode, 0)  # sem âncora, o corte passa
        cut = self.marque("--ancora", anchor)
        self.assertEqual(cut.returncode, 1)
        self.assertIn("cortado", json.loads(cut.stdout)["quebra"]["motivo"])

    def test_bad_usage_and_bad_anchor(self):
        self.assertEqual(self.marque("--outra").returncode, 2)
        bad = self.marque("--ancora", "lixo")
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn("Traceback", bad.stderr)

    def test_anchor_is_not_printed_when_chain_is_broken(self):
        self.log.write_text(self.lines[0].replace("e0", "XX") + "\n")
        result = self.marque("--ancora")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["ok"])


class StateDirTest(unittest.TestCase):
    def test_state_dir_is_created_private(self):
        base = Path(tempfile.mkdtemp())
        with mock.patch.multiple(paths, RUNTIME=base / "run", STATE_DIR=base / "state"):
            paths.ensure_dirs()
        self.assertEqual((base / "state").stat().st_mode & 0o777, 0o700)
        self.assertEqual((base / "run").stat().st_mode & 0o777, 0o700)

    def test_installer_makes_state_dir_private(self):
        text = (ROOT / "instalar.sh").read_text()
        self.assertIn('chmod 700 "${XDG_STATE_HOME:-$HOME/.local/state}/marque"', text)


class RobustnessTest(TempCase):
    def test_corrupt_or_missing_state_never_raises(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        variants = [None, "", "{lixo", "[]", "null", '"texto"', '{"acoes": 5, "fase": 7, "mensagem": {"a": 1}}',
                    '{"acoes": [1, null, {"risco": ["x"]}], "fase": null}', "\x00\xff"]
        for content in variants:
            with self.subTest(content=content):
                paths.STATE_FILE.unlink(missing_ok=True)
                if content is not None:
                    paths.STATE_FILE.write_bytes(content.encode("utf-8", "surrogatepass"))
                for command in ("status", "texto abra"):
                    code, body = remoto.handle(command, runner=runner)
                    self.assertIn(code, (remoto.OK, remoto.NO_RESULT, remoto.FAIL))
                    json.dumps(body)  # serializável
                    self.assertIsInstance(body["fase"], str)
                    self.assertIsInstance(body["acoes"], list)

    def test_state_file_is_a_directory(self):
        paths.STATE_FILE.mkdir()
        code, body = remoto.handle("status")
        self.assertEqual((code, body["fase"]), (remoto.OK, "parado"))

    def test_script_with_corrupt_state_prints_json_not_traceback(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "run" / "marque"
        run.mkdir(parents=True, mode=0o700)
        (tmp / "run").chmod(0o700)
        (run / "state.json").write_text("{corrompido")
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "XDG_RUNTIME_DIR": str(tmp / "run"),
               "SSH_ORIGINAL_COMMAND": "status", "MARQUE_LANGUAGE": "pt-BR"}
        result = subprocess.run([str(ROOT / "bin" / "marque-remoto")], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(json.loads(result.stdout)["fase"], "parado")


class WebhookTimeoutTest(TempCase):
    def test_slow_server_ends_in_error_and_leaves_no_process_behind(self):
        slow = FakeWebhook(delay=6)
        self.addCleanup(slow.close)
        env_file = self.tmp / "openbot.env"
        fd = os.open(env_file, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(f"OPENBOT_WEBHOOK_URL={slow.url}\nOPENBOT_WEBHOOK_SECRET={SECRET}\n")
        script = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\nfrom marque import openbot\n"
                  "try:\n openbot.send('tarefa', openbot.load_credentials(), timeout=0.5)\n"
                  "except openbot.OpenbotError as exc:\n print('ERRO', exc); sys.exit(1)\n")
        env = {"PATH": os.environ["PATH"], "MARQUE_OPENBOT_ENV": str(env_file), "MARQUE_LANGUAGE": "pt-BR"}
        started = time.monotonic()
        child = subprocess.Popen([sys.executable, "-I", "-c", script], env=env, stdout=subprocess.PIPE, text=True)
        try:
            output, _ = child.communicate(timeout=5)  # bem antes dos 6 s do servidor
        except subprocess.TimeoutExpired:
            child.kill()
            self.fail("o envio não respeitou o timeout")
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(child.returncode, 1)
        self.assertIn("ERRO", output)
        self.assertNotIn(SECRET, output)
        self.assertIsNotNone(child.poll())  # terminou: nada ficou pendurado


if __name__ == "__main__":
    unittest.main()
