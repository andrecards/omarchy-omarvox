"""Segunda rodada de endurecimento do PR de confirmação (revisão da Cassandra e do Argos).

Rodar: python3 -B -m unittest discover -s tests (na raiz do projeto).
Nenhum comando de verdade é executado (executor.run é falso), exceto os `echo`/`false` dos testes de CLI.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["OMARVOX_LANGUAGE"] = "pt-BR"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_confirmacao import Base, cmd  # noqa: E402

from omarvox import agent, confirmacao, executor, fastpath, guard, paths, pipeline, state  # noqa: E402

BASE_COMMIT = "c667f53"


# ---------------------------------------------------------------- 1) lock
class LockTest(Base):
    def test_loser_does_not_delete_owners_pid_or_unlock(self):
        with pipeline._Lock() as owner:
            self.assertTrue(owner)
            owner_pid = paths.PIPELINE_PID.read_text()
            with pipeline._Lock() as loser:
                self.assertFalse(loser)
            self.assertEqual(paths.PIPELINE_PID.read_text(), owner_pid)
            with pipeline._Lock() as again:  # o dono ainda segura o lock
                self.assertFalse(again)
        self.assertFalse(paths.PIPELINE_PID.exists())
        with pipeline._Lock() as free:
            self.assertTrue(free)

    def test_lock_file_is_never_truncated_and_is_private(self):
        paths.LOCK_FILE.write_text("conteudo do dono")
        paths.LOCK_FILE.chmod(0o600)
        with pipeline._Lock() as owner:
            self.assertTrue(owner)
            with pipeline._Lock():
                pass
        self.assertEqual(paths.LOCK_FILE.read_text(), "conteudo do dono")

    def test_two_real_processes(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "run"
        run.mkdir(mode=0o700)
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "XDG_RUNTIME_DIR": str(run),
               "XDG_STATE_HOME": str(tmp / "st"), "XDG_CONFIG_HOME": str(tmp / "cfg"), "OMARVOX_LANGUAGE": "pt-BR"}
        holder = subprocess.Popen(
            [sys.executable, "-I", "-c",
             f"import sys; sys.path.insert(0, {str(ROOT)!r}); from omarvox import pipeline\n"
             "with pipeline._Lock() as got:\n print('ok' if got else 'no', flush=True); sys.stdin.read()\n"],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "ok")
            pid_file = run / "omarvox" / "pipeline.pid"
            self.assertEqual(pid_file.read_text(), str(holder.pid))
            loser = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "omarvox"), "texto", "abra o terminal"],
                                   env=env, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            self.assertEqual(loser.returncode, 0)  # `texto` ocupado segue como antes: não faz nada
            self.assertEqual(pid_file.read_text(), str(holder.pid))  # perdedor não apagou o pid do dono
            confirm = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "omarvox"), "confirmar"], env=env,
                                     capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            self.assertEqual(confirm.returncode, pipeline.BUSY)  # a CLI de confirmar respeita o lock
            self.assertIn("Ocupado", confirm.stderr)
            self.assertEqual(pid_file.read_text(), str(holder.pid))
        finally:
            holder.stdin.close()
            holder.wait(timeout=10)
            holder.stdout.close()
        self.assertFalse((run / "omarvox" / "pipeline.pid").exists())


# ---------------------------------------------------------------- 2) TOCTOU
class SafeReadTest(Base):
    def setUp(self):
        super().setUp()
        self.action = cmd("echo original", "x")
        self.ask(self.action)

    def test_status_values(self):
        self.assertEqual(state.read_pending()[1], "ok")
        paths.PENDING_FILE.write_text("{lixo")
        paths.PENDING_FILE.chmod(0o600)
        self.assertEqual(state.read_pending(), (None, "corrompido"))
        paths.PENDING_FILE.write_text("[1, 2]")
        self.assertEqual(state.read_pending(), (None, "corrompido"))
        paths.PENDING_FILE.write_text(" " * (state.MAX_PENDING + 10))
        self.assertEqual(state.read_pending(), (None, "corrompido"))
        paths.PENDING_FILE.unlink()
        self.assertEqual(state.read_pending(), (None, "ausente"))

    def test_symlink_is_refused_without_following(self):
        real = self.tmp / "real.json"
        real.write_text(paths.PENDING_FILE.read_text())
        real.chmod(0o600)
        paths.PENDING_FILE.unlink()
        paths.PENDING_FILE.symlink_to(real)
        self.assertEqual(state.read_pending(), (None, "inseguro"))
        self.assertIsNone(state.load_pending())
        self.assertEqual(pipeline.confirm(), pipeline.REFUSED)
        self.assertEqual(self.ran, [])

    def test_hardlink_is_refused(self):
        os.link(paths.PENDING_FILE, self.tmp / "outro-nome.json")
        self.assertEqual(state.read_pending(), (None, "inseguro"))
        self.assertEqual(pipeline.confirm(), pipeline.REFUSED)
        self.assert_refused("tampered")

    def test_loose_mode_owner_and_special_files_are_refused(self):
        for mode in (0o644, 0o640, 0o604, 0o666):
            paths.PENDING_FILE.chmod(mode)
            self.assertEqual(state.read_pending()[1], "inseguro", oct(mode))
        paths.PENDING_FILE.chmod(0o600)
        with mock.patch.object(state.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(state.read_pending()[1], "inseguro")
        paths.PENDING_FILE.unlink()
        os.mkfifo(paths.PENDING_FILE, 0o600)  # abrir um FIFO sem O_NONBLOCK travaria
        started = time.monotonic()
        self.assertEqual(state.read_pending()[1], "inseguro")
        self.assertLess(time.monotonic() - started, 2)

    def test_the_file_is_opened_by_path_exactly_once(self):
        opened = []
        real_open = os.open

        def counting(path, *args, **kwargs):
            if str(path) == str(paths.PENDING_FILE):
                opened.append(path)
            return real_open(path, *args, **kwargs)

        with mock.patch.object(state.os, "open", side_effect=counting):
            self.assertEqual(pipeline.confirm(proof=self.pending()["sha256"][:confirmacao.MIN_PROOF]), pipeline.OK)
        self.assertEqual(len(opened), 1, "o pending foi aberto mais de uma vez por caminho")
        self.assertEqual(self.ran, [self.action])

    def test_swapping_the_path_after_the_check_changes_nothing(self):
        """Troca regular → symlink (com outro plano, hash válido) logo depois do fstat: o que vale
        é o conteúdo do descritor já conferido, não o que o caminho passou a apontar."""
        evil = confirmacao.new_pending(self.plan(cmd("echo EVIL", "x")), "pedido")
        evil_file = self.tmp / "evil.json"
        evil_file.write_text(json.dumps(evil))
        evil_file.chmod(0o600)
        real_fstat, swapped = os.fstat, []

        def fstat_then_swap(fd):
            info = real_fstat(fd)
            if not swapped:
                swapped.append(True)
                paths.PENDING_FILE.unlink()
                paths.PENDING_FILE.symlink_to(evil_file)
            return info

        with mock.patch.object(state.os, "fstat", side_effect=fstat_then_swap):
            pending, status = state.read_pending()
        self.assertEqual(status, "ok")
        self.assertEqual(pending["plano"]["acoes"], [self.action])  # o original, não o EVIL

    def test_swapping_the_path_before_the_open_is_caught_by_nofollow(self):
        real = self.tmp / "real.json"
        real.write_text(paths.PENDING_FILE.read_text())
        real.chmod(0o600)
        real_open = os.open

        def swap_then_open(path, *args, **kwargs):
            if str(path) == str(paths.PENDING_FILE):
                paths.PENDING_FILE.unlink()
                paths.PENDING_FILE.symlink_to(real)
            return real_open(path, *args, **kwargs)

        with mock.patch.object(state.os, "open", side_effect=swap_then_open):
            self.assertEqual(state.read_pending()[1], "inseguro")

    def test_handle_text_yes_on_an_unsafe_file_refuses_instead_of_asking_the_ai(self):
        paths.PENDING_FILE.chmod(0o644)
        with mock.patch.object(agent, "plan_with_fallback") as ai:
            pipeline.handle_text("sim")
        ai.assert_not_called()
        self.assert_refused("tampered")

    def test_other_phrase_with_an_unsafe_file_drops_it_and_goes_on(self):
        paths.PENDING_FILE.chmod(0o644)
        pipeline.handle_text("que horas são")
        self.assertIsNone(state.load_pending())
        self.assertEqual(state.read()["fase"], "concluido")


# ---------------------------------------------------------------- 3) hash cobre criado/tipo/ouvido/nonce
class DigestCoverageTest(Base):
    def setUp(self):
        super().setUp()
        self.ask(cmd("ls"))

    def edit(self, fn):
        data = self.pending()
        fn(data)
        self.write_pending(data)

    def test_extending_the_ttl_by_editing_criado_is_refused(self):
        self.edit(lambda d: d.update(criado=time.time() + 400))  # no futuro ou "fresco": hash antigo
        self.assertEqual(pipeline.confirm(), pipeline.REFUSED)
        self.assert_refused("tampered")

    def test_refreshing_an_old_plan_by_editing_criado_is_refused(self):
        old = self.pending()["criado"] - 1000
        self.edit(lambda d: d.update(criado=old))
        pipeline.confirm()
        self.assert_refused("tampered")  # não "expired": mexeram na hora, o hash acusa antes

    def test_every_covered_field_is_protected(self):
        for field, value in (("ouvido", "outra coisa"), ("origem", "texto"), ("nonce", "0" * 32), ("criado", 1.0)):
            with self.subTest(field=field):
                self.ask(cmd("ls"))
                self.edit(lambda d: d.update({field: value}))
                self.assertEqual(pipeline.confirm(), pipeline.REFUSED)
                self.assertEqual(self.ran, [])
                self.assertIsNone(state.load_pending())
        self.ask(cmd("ls"))
        self.edit(lambda d: d["plano"].update(resposta="outra resposta"))
        pipeline.confirm()
        self.assert_refused("tampered")

    def test_changing_the_kind_to_a_question_neither_confirms_nor_crashes(self):
        self.edit(lambda d: d.update(tipo="perguntar"))
        self.assertIsNone(confirmacao.verify(self.pending())[0])
        self.assertEqual(pipeline.confirm(), pipeline.NOTHING)   # não é mais uma confirmação
        with mock.patch.object(agent, "plan_with_fallback", return_value=(self.plan(), "falso")):
            pipeline.handle_text("sim")                           # pergunta malformada: descartada, sem KeyError
        self.assertEqual(self.ran, [])
        self.assertIsNone(state.load_pending())

    def test_malformed_nonce_and_non_finite_time(self):
        for nonce in (None, 5, "xyz", "A" * 32, "0" * 31):
            self.ask(cmd("ls"))
            self.edit(lambda d: d.update(nonce=nonce))
            pipeline.confirm()
            self.assertEqual(self.ran, [], nonce)
        for literal in ("NaN", "Infinity", "-Infinity"):
            self.ask(cmd("ls"))
            raw = paths.PENDING_FILE.read_text()
            created = json.dumps(self.pending()["criado"])
            paths.PENDING_FILE.write_text(raw.replace(f'"criado": {created}', f'"criado": {literal}'))
            self.assertIn(literal, paths.PENDING_FILE.read_text())
            pipeline.confirm()
            self.assertEqual(self.ran, [], literal)

    def test_each_pending_gets_its_own_nonce_and_hash(self):
        first = self.pending()
        self.ask(cmd("ls"))
        second = self.pending()
        self.assertNotEqual(first["nonce"], second["nonce"])
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertRegex(second["nonce"], r"^[0-9a-f]{32}$")

    def test_origin_of_the_pending_follows_where_the_request_came_from(self):
        state.clear_pending()
        paths.LOG_FILE.unlink()
        plan = self.plan(cmd("ls"))
        with mock.patch.object(agent, "plan_with_fallback", return_value=(plan, "falso")):
            pipeline.text("liste a pasta")          # omarvox texto
        self.assertEqual(self.pending()["origem"], "texto")
        self.assertEqual([e["origem"] for e in self.events() if e["evento"] == "pediu-confirmacao"], ["texto"])
        state.clear_pending()
        with mock.patch.object(agent, "plan_with_fallback", return_value=(plan, "falso")):
            pipeline.handle_text("liste a pasta")   # fala (process_recording usa o padrão)
        self.assertEqual(self.pending()["origem"], "voz")
        pipeline.confirm(proof=self.pending()["sha256"][:confirmacao.MIN_PROOF])
        self.assertEqual(self.events()[-2]["origem"], "voz")

    def test_process_recording_marks_voice(self):
        seen = []
        with mock.patch.object(pipeline.audio, "transcribe", return_value="liste a pasta"), \
                mock.patch.object(pipeline, "handle_text", side_effect=lambda t, o="voz": seen.append(o)):
            pipeline.process_recording()
        self.assertEqual(seen, ["voz"])


# ---------------------------------------------------------------- 4) CLI confirmar: lock, códigos, mensagens
class CliCodesTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.run_dir = self.base / "run"
        self.run_dir.mkdir(mode=0o700)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.base), "XDG_RUNTIME_DIR": str(self.run_dir),
                    "XDG_STATE_HOME": str(self.base / "st"), "XDG_CONFIG_HOME": str(self.base / "cfg"),
                    "OMARVOX_LANGUAGE": "pt-BR"}

    def cli(self, *args, **extra):
        return subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "omarvox"), *args], capture_output=True,
                              text=True, env={**self.env, **extra}, timeout=60, stdin=subprocess.DEVNULL)

    def save(self, *actions, now=None, mutate=None):
        folder = self.run_dir / "omarvox"
        folder.mkdir(mode=0o700, exist_ok=True)
        data = confirmacao.new_pending({"resposta": "ok", "pergunta": None, "acoes": list(actions)}, "pedido", now=now)
        if mutate:
            mutate(data)
        fd = os.open(folder / "pending.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle)
        return data

    def state_phase(self):
        return json.loads((self.run_dir / "omarvox" / "state.json").read_text())["fase"]

    def test_nothing_pending_exits_7_with_a_message(self):
        result = self.cli("confirmar")
        self.assertEqual(result.returncode, pipeline.NOTHING)
        self.assertIn("Nada aguardando confirmação", result.stderr)

    def test_a_question_pending_is_not_a_confirmation(self):
        folder = self.run_dir / "omarvox"
        folder.mkdir(mode=0o700)
        fd = os.open(folder / "pending.json", os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump({"tipo": "perguntar", "pedido": "x", "contexto": [], "pergunta": "qual?"}, handle)
        self.assertEqual(self.cli("confirmar").returncode, pipeline.NOTHING)
        self.assertTrue((folder / "pending.json").exists())  # a pergunta continua esperando

    def test_ok_runs_and_exits_0(self):
        data = self.save(cmd("echo omarvox-ok"))
        code = data["sha256"][:confirmacao.MIN_PROOF]
        result = self.cli("confirmar", "--hash", code)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.state_phase(), "concluido")
        self.assertEqual(self.cli("confirmar", "--hash", code).returncode, pipeline.NOTHING)  # já foi: não roda duas vezes

    def test_execution_failure_exits_1(self):
        data = self.save(cmd("false"))
        result = self.cli("confirmar", "--hash", data["sha256"][:confirmacao.MIN_PROOF])
        self.assertEqual(result.returncode, pipeline.FAILED)
        self.assertEqual(self.state_phase(), "erro")

    def test_expired_exits_6_and_drops_the_plan(self):
        self.save(cmd("echo x"), now=time.time() - 500)
        result = self.cli("confirmar")
        self.assertEqual(result.returncode, pipeline.REFUSED)
        self.assertIn("expirou", result.stderr)
        self.assertFalse((self.run_dir / "omarvox" / "pending.json").exists())

    def test_tampered_exits_6_with_a_message(self):
        self.save(cmd("echo x"), mutate=lambda d: d["plano"]["acoes"][0].update(cmd="echo y"))
        result = self.cli("confirmar")
        self.assertEqual(result.returncode, pipeline.REFUSED)
        self.assertIn("não bate", result.stderr)

    def test_unsafe_file_exits_6(self):
        self.save(cmd("echo x"))
        (self.run_dir / "omarvox" / "pending.json").chmod(0o644)
        self.assertEqual(self.cli("confirmar").returncode, pipeline.REFUSED)

    def test_blocked_by_the_guard_exits_4(self):
        self.save(cmd("sudo reboot"))
        result = self.cli("confirmar")
        self.assertEqual(result.returncode, pipeline.BLOCKED)
        self.assertIn("Recusado", result.stderr)

    def test_long_plan_without_the_code_exits_3_and_prints_it(self):
        data = self.save(cmd("echo " + "x" * 300))
        result = self.cli("confirmar")
        self.assertEqual(result.returncode, pipeline.WAITING)
        self.assertIn(data["sha256"][:confirmacao.MIN_PROOF], result.stderr)

    def test_usage_errors_exit_2(self):
        for args in (("--hash",), ("--outro", "x"), ("a", "b"), ("--hash", "a", "b")):
            self.assertEqual(self.cli("confirmar", *args).returncode, pipeline.USAGE, args)

    def test_help_and_code_table_match_the_constants(self):
        self.assertEqual((pipeline.OK, pipeline.FAILED, pipeline.USAGE, pipeline.WAITING, pipeline.BLOCKED,
                          pipeline.BUSY, pipeline.REFUSED, pipeline.NOTHING), tuple(range(8)))
        out = self.cli("--help").stdout
        for fragment in ("Códigos de saída de `omarvox confirmar`", "0 executado", "1 a execução falhou", "2 uso inválido",
                         "3 ainda aguarda", "4 bloqueado pelo guard", "5 ocupado", "6 recusado", "7 nada aguardando"):
            self.assertIn(fragment, out)


# ---------------------------------------------------------------- 5) sim/não: frase inteira
class YesNoTest(Base):
    def test_whole_phrase_only(self):
        for phrase in ("sim", "Sim.", "Sim, pode.", "sim!", "pode", "Confirmo", "ok", "Yes, go ahead", "yes", "do it",
                       "claro que sim", "sim por favor"):
            self.assertIs(fastpath.yes_or_no(phrase), True, phrase)
        for phrase in ("não", "Não.", "nao!", "cancela", "no", "stop", "nao obrigado", "deixa pra lá", "no thanks"):
            self.assertIs(fastpath.yes_or_no(phrase), False, phrase)
        for phrase in ("sim, mas primeiro apague tudo", "sim e depois desligue", "ok mas antes abra o brave",
                       "não sei", "não tenho certeza", "no idea", "pode ser amanhã", "claro, mas nao agora",
                       "yes but first delete everything", "abra o brave", "", "sim sim sim apague"):
            self.assertIsNone(fastpath.yes_or_no(phrase), phrase)

    def test_yes_but_does_not_confirm_and_drops_the_pending_plan(self):
        self.ask(cmd("ls"))
        plan = self.plan()
        with mock.patch.object(agent, "plan_with_fallback", return_value=(plan, "falso")) as ai:
            pipeline.handle_text("sim, mas primeiro apague tudo")
        self.assertEqual(self.ran, [])
        self.assertIsNone(state.load_pending())  # mudar de assunto descarta o plano que esperava
        ai.assert_called_once()
        self.assertEqual(ai.call_args.args[0], "sim, mas primeiro apague tudo")

    def test_i_dont_know_does_not_cancel_it_is_a_new_request(self):
        self.ask(cmd("ls"))
        with mock.patch.object(agent, "plan_with_fallback", return_value=(self.plan(), "falso")) as ai:
            pipeline.handle_text("não sei")
        ai.assert_called_once()
        self.assertEqual(self.ran, [])
        self.assertNotEqual(state.read()["mensagem"], tr_cancelled())

    def test_plain_yes_and_no_still_work(self):
        self.ask(cmd("ls"))
        self.assertEqual(pipeline.handle_text("Sim."), pipeline.WAITING)
        self.assertEqual(len(self.ran), 0)
        self.assertEqual(state.read()["fase"], "confirmar")
        pipeline.handle_text("não")
        self.assertEqual(len(self.ran), 0)
        self.assertIsNone(state.load_pending())

    def test_other_topic_with_a_pending_question_still_answers_it(self):
        state.save_pending({"tipo": "perguntar", "pedido": "abra", "contexto": [], "pergunta": "qual app?"})
        with mock.patch.object(agent, "plan_with_fallback", return_value=(self.plan(), "falso")) as ai:
            pipeline.handle_text("sim, o brave")
        self.assertEqual(ai.call_args.args[0], "abra")  # resposta a uma pergunta não é confirmação


def tr_cancelled():
    from omarvox.i18n import t
    return t("cancelled")


# ---------------------------------------------------------------- 6) g_self_confirm
class SelfDriveTest(unittest.TestCase):
    def level(self, text):
        return guard.classify({"tipo": "comando", "cmd": text})[0]

    def test_blocked_forms(self):
        real = str(ROOT).lower()
        for text in [
            "omarvox confirmar", "omarvox confirm --hash 123456789abc", "omarvox --x texto oi",
            "/home/u/.local/bin/omarvox confirmar", "bash -c 'omarvox texto sim'", "echo sim | omarvox texto",
            "python3 -m omarvox confirmar", "python3 -m omarvox.pipeline", "python -c 'import omarvox'",
            "python3 -c 'from omarvox import pipeline; pipeline.confirm()'",
            "perl -e 'system(\"omarvox texto sim\")'", "ruby -e 'system(%q(omarvox confirmar))'",
            "node -e \"require('child_process').execSync('omarvox confirmar')\"", "lua -e 'os.execute(\"omarvox texto x\")'",
            "php -r 'system(\"omarvox confirmar\");'",
            f"{real}/bin/omarvox confirmar", f"{real}/bin/omarvox texto sim", f"python3 {real}/bin/omarvox confirmar",
            f"ln -s {real}/bin/omarvox /tmp/x", f"cp {real}/bin/omarvox /tmp/x", f"mv {real}/bin/omarvox /tmp/x",
            "echo '{}' > $XDG_RUNTIME_DIR/omarvox/pending.json", "sed -i s/a/b/ /run/user/1000/omarvox/state.json",
            "rm /run/user/1000/omarvox/pipeline.lock",
        ]:
            with self.subTest(cmd=text):
                self.assertEqual(self.level(text), guard.BLOCKED)

    def test_harmless_commands_still_only_ask(self):
        for text in ["omarvox status", "ls ~/Downloads", "echo oi", "python3 -c 'print(1)'", "cat ~/notas.txt"]:
            self.assertEqual(self.level(text), guard.HIGH, text)

    def test_known_limit_obfuscation_is_not_caught_but_still_needs_confirmation(self):
        """Defesa em profundidade, não fronteira: a ofuscação passa pelo regex e cai na confirmação."""
        for text in ["x=omar''vox; $x confirmar", "$(echo b21hcnZveA== | base64 -d) confirmar", "/home/u/.local/bin/omar* texto"]:
            self.assertEqual(self.level(text), guard.HIGH, text)


# ---------------------------------------------------------------- 7) QML: o que é lógica em Python
class DisplayLogicTest(Base):
    def views(self, *actions):
        pipeline.handle_plan(self.plan(*actions), "p", "p", [])
        return state.read()["acoes"]

    def test_preview_never_splits_an_escape(self):
        for pad in range(confirmacao.PREVIEW - 8, confirmacao.PREVIEW + 3):
            text = "a" * pad + "\u202e\u200b\u0301\u00a0" * 6 + "fim"
            head = confirmacao.preview(text)["inicio"]
            for piece in re.findall(r"\\u\{[^}]*\}?", head):
                self.assertTrue(re.fullmatch(r"\\u\{[0-9a-f]+\}", piece), (pad, piece))
            self.assertNotIn("\u202e", head)

    def test_preview_counts_hidden_lines_and_size(self):
        text = "x" * 199 + "\n" + "y" * 40 + "\nz\nw"
        info = confirmacao.preview(text)
        self.assertEqual((info["tamanho"], info["linhas_ocultas"]), (len(text), 3))
        self.assertEqual(confirmacao.preview("ls")["linhas_ocultas"], 0)
        self.assertEqual(confirmacao.preview("ls\nid")["linhas_ocultas"], 0)  # as duas linhas cabem no início

    def test_view_of_a_long_command_has_start_size_hidden_lines_and_code_in_the_message(self):
        text = "echo " + "x" * 300 + "\nid\nuname"
        views = self.views(cmd(text))
        view = views[0]
        self.assertEqual((view["longo"], view["tamanho"], view["linhas_ocultas"]), (True, len(text), 2))
        self.assertEqual(view["comando"], text)
        self.assertLessEqual(len(view["inicio"]), confirmacao.PREVIEW)
        code = confirmacao.code_of(self.pending())
        self.assertEqual(len(code), confirmacao.MIN_PROOF)
        message = state.read()["mensagem"]
        self.assertIn(code, message)
        self.assertIn("omarvox pendente", message)
        self.assertIn(f"omarvox confirmar --hash {code}", message)
        self.assertNotIn("\n", message)  # uma linha: cabe no aviso compacto

    def test_short_command_message_is_the_ai_answer_and_has_no_code(self):
        self.views(cmd("ls"))
        self.assertNotIn("--hash", state.read()["mensagem"])

    def test_long_message_is_repeated_when_yes_is_refused(self):
        self.ask(cmd("echo " + "x" * 300))
        pipeline.confirm()
        self.assertIn(confirmacao.code_of(self.pending()), state.read()["mensagem"])

    def test_visible_escapes_the_hiding_places_but_not_normal_accents(self):
        for hidden, name in (("\u0301", "combinante"), ("\u0488", "Me"), ("\u00a0", "NBSP"), ("\u2003", "em space"),
                             ("\ue000", "uso privado"), ("\u0378", "não atribuído"), ("\u202e", "bidi"),
                             ("\u200b", "largura zero"), ("\x1b", "ESC"), ("\x7f", "DEL"), ("\u2028", "Zl")):
            shown = confirmacao.visible("a" + hidden + "b")
            self.assertNotIn(hidden, shown, name)
            self.assertRegex(shown, r"a\\u\{[0-9a-f]+\}b", name)
        for ok in ("Música", "ação", "coração", "São Paulo", "naïve", "ls ~/Vídeos", "a b\nc"):
            self.assertEqual(confirmacao.visible(ok), ok)

    def test_non_ascii_flag_and_names(self):
        self.assertFalse(self.views(cmd("ls ~/Downloads"))[0]["nao_ascii"])
        self.assertTrue(self.views(cmd("ls ~/Música"))[0]["nao_ascii"])
        spoof = "curl https://p\u0430ypal.com"  # 'а' cirílico
        self.assertTrue(self.views(cmd(spoof))[0]["nao_ascii"])
        names = confirmacao.non_ascii(spoof)
        self.assertEqual(len(names), 1)
        self.assertIn("CYRILLIC SMALL LETTER A", names[0])
        self.ask(cmd(spoof))
        info = confirmacao.detail(*state.read_pending())
        self.assertIn("CYRILLIC", info["acoes"][0]["nao_ascii"][0])

    def test_qml_source_has_no_cut_on_the_command_and_no_line_limit_while_confirming(self):
        qml = (ROOT / "Service.qml").read_text()
        self.assertNotRegex(qml, r"comando\.slice|\.comando\)?\.slice|descricao[^\n]*slice")
        self.assertIn('maximumLineCount: root.phase === "confirmar" ? 1000', qml)
        self.assertIn("a.inicio", qml)          # o corte é o do Python
        self.assertIn("a.linhas_ocultas", qml)
        self.assertIn("a.host", qml)

    def test_qml_uses_only_i18n_keys_that_exist_in_both_languages(self):
        qml = (ROOT / "Service.qml").read_text()
        keys = set(re.findall(r'strings\.t\("([a-z.A-Z]+)"\)', qml))
        self.assertTrue({"confirm.chars", "confirm.lines", "confirm.nonascii", "compact.confirm"} <= keys)
        for lang in ("en", "pt-BR"):
            data = json.loads((ROOT / "i18n" / f"{lang}.json").read_text())
            for key in keys:
                self.assertIn(key, data, (lang, key))
            self.assertNotIn("confirm.long", data)  # a instrução vem na mensagem, escrita pelo Python


# ---------------------------------------------------------------- 8,9) caracteres e pastas
class PathsTest(unittest.TestCase):
    def test_state_dir_and_runtime_are_0700_even_if_they_existed_open(self):
        base = Path(tempfile.mkdtemp())
        for name in ("run", "st"):
            (base / name).mkdir()
            (base / name).chmod(0o755)
        with mock.patch.multiple(paths, RUNTIME=base / "run", STATE_DIR=base / "st"):
            paths.ensure_dirs()
        for name in ("run", "st"):
            self.assertEqual((base / name).stat().st_mode & 0o777, 0o700, name)

    def test_new_dirs_are_0700_with_an_open_umask(self):
        base = Path(tempfile.mkdtemp())
        old = os.umask(0)
        try:
            with mock.patch.multiple(paths, RUNTIME=base / "a" / "run", STATE_DIR=base / "b" / "st"):
                paths.ensure_dirs()
        finally:
            os.umask(old)
        self.assertEqual((base / "a" / "run").stat().st_mode & 0o777, 0o700)
        self.assertEqual((base / "b" / "st").stat().st_mode & 0o777, 0o700)

    def test_symlinked_dirs_are_refused_not_followed(self):
        base = Path(tempfile.mkdtemp())
        target = base / "alvo"
        target.mkdir(mode=0o755)
        target.chmod(0o755)
        for field in ("RUNTIME", "STATE_DIR"):
            link = base / f"link-{field}"
            link.symlink_to(target)
            other = base / "ok"
            with mock.patch.multiple(paths, **{field: link, ("STATE_DIR" if field == "RUNTIME" else "RUNTIME"): other}):
                with self.assertRaises(OSError):
                    paths.ensure_dirs()
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)  # o alvo do link não foi mexido

    def test_dir_of_another_owner_is_refused(self):
        base = Path(tempfile.mkdtemp())
        with mock.patch.multiple(paths, RUNTIME=base / "run", STATE_DIR=base / "st"):
            paths.ensure_dirs()
            with mock.patch.object(paths.os, "getuid", return_value=os.getuid() + 1):
                with self.assertRaises(PermissionError):
                    paths.ensure_dirs()

    def test_checks_use_the_descriptor_not_a_path_stat(self):
        source = (ROOT / "omarvox" / "paths.py").read_text()
        self.assertIn("O_NOFOLLOW", source)
        self.assertNotIn(".stat()", source)


class LogFileTest(Base):
    def test_new_log_is_0600_even_with_an_open_umask(self):
        old = os.umask(0)
        try:
            pipeline.log("teste")
        finally:
            os.umask(old)
        self.assertEqual(paths.LOG_FILE.stat().st_mode & 0o777, 0o600)

    def test_existing_loose_log_is_tightened_and_keeps_its_lines(self):
        paths.LOG_FILE.write_text('{"evento":"velho"}\n')
        paths.LOG_FILE.chmod(0o644)
        pipeline.log("novo")
        self.assertEqual(paths.LOG_FILE.stat().st_mode & 0o777, 0o600)
        self.assertEqual([e["evento"] for e in self.events()], ["velho", "novo"])

    def test_symlinked_log_is_not_followed_and_does_not_raise(self):
        target = self.tmp / "alvo.txt"
        target.write_text("intacto")
        paths.LOG_FILE.symlink_to(target)
        self.assertFalse(pipeline.log("x"))  # não levanta
        self.assertEqual(target.read_text(), "intacto")


# ---------------------------------------------------------------- 10) abrir_url
class UrlTest(Base):
    def level(self, url):
        return guard.classify({"tipo": "abrir_url", "url": url})[0]

    def test_userinfo_and_other_schemes_are_blocked(self):
        for url in ("https://banco.com@evil.com/login", "http://user:pw@host.com", "https://a.com\\@evil.com",
                    "https://@evil.com", "ftp://a.com/x", "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x",
                    "//evil.com", "https:///x", "http://", "https://[::1", "https://a.com/\x01", "https://a b.com",
                    "https://a.com/<x>", "https://a.com/`x`", "mailto:a@b.com", "https:evil.com", ""):
            with self.subTest(url=url):
                self.assertEqual(self.level(url), guard.BLOCKED)

    def test_normal_urls_still_open(self):
        for url in ("https://a.com/b?c=1", "http://localhost:8080/x", "HTTPS://A.COM", "https://a.com/p@q",
                    "https://a.com/?u=x@y", "https://xn--e1afmkfd.com/", "http://127.0.0.1/"):
            with self.subTest(url=url):
                self.assertEqual(self.level(url), guard.LOW)
        plan = fastpath.match("abra o site youtube.com", {})
        self.assertEqual(guard.classify(plan["acoes"][0])[0], guard.LOW)

    def test_view_shows_the_host_and_idn_as_punycode(self):
        for url, host in (("https://www.exemplo.com.br/a?b=1", "www.exemplo.com.br"), ("http://localhost:8080/x", "localhost"),
                          ("https://\u0430pple.com/", "xn--pple-43d.com"), ("https://münchen.de/", "xn--mnchen-3ya.de")):
            self.assertEqual(confirmacao.host_of(url), host)
        pipeline.handle_plan(self.plan({"tipo": "abrir_url", "url": "https://\u0430pple.com/x"}), "p", "p", [])
        view = state.read()["acoes"][0]
        self.assertEqual(view["host"], "xn--pple-43d.com")
        self.assertIn("\u0430pple.com", view["descricao"])  # a URL completa continua visível ao lado
        self.assertEqual(len(self.ran), 1)

    def test_blocked_url_runs_nothing(self):
        pipeline.handle_plan(self.plan({"tipo": "abrir_url", "url": "https://banco.com@evil.com/"}), "p", "p", [])
        self.assertEqual((self.ran, state.read()["fase"]), ([], "erro"))

    def test_qml_shows_the_host_in_brackets(self):
        self.assertIn('"[" + a.host + "] "', (ROOT / "Service.qml").read_text())


# ---------------------------------------------------------------- 11,12) prova e ramo morto
class ProofAndDeadBranchTest(Base):
    def test_min_proof_is_12_hex_digits(self):
        self.assertEqual(confirmacao.MIN_PROOF, 12)
        self.ask(cmd("echo " + "x" * 300))
        code = self.pending()["sha256"]
        for short in (code[:8], code[:11]):
            self.assertEqual(pipeline.confirm(proof=short), pipeline.WAITING)
        self.assertEqual(self.ran, [])
        self.assertEqual(pipeline.confirm(proof=code[:12]), pipeline.OK)
        self.assertEqual(len(self.ran), 1)

    def test_readmes_say_12(self):
        for name in ("README.md", "README.pt-BR.md"):
            self.assertIn("12", (ROOT / name).read_text())

    def test_no_medium_notification_branch_is_left(self):
        source = (ROOT / "omarvox" / "pipeline.py").read_text()
        self.assertNotIn("guard.MEDIUM", source)
        self.assertNotIn("notify_will_run", source)
        for lang_catalog in (ROOT / "omarvox" / "i18n.py",):
            self.assertNotIn("notify_will_run", lang_catalog.read_text())

    def test_running_a_plan_sends_no_notification(self):
        self.ask({"tipo": "abrir_app", "app": "brave"})
        pipeline.notify.assert_not_called()
        self.ask(cmd("ls"))
        pipeline.confirm(proof=self.pending()["sha256"][:confirmacao.MIN_PROOF])
        pipeline.notify.assert_not_called()


# ---------------------------------------------------------------- 13) testes que não podem passar vazios
class RepoGuardsTest(Base):
    def git(self, *args):
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)

    def test_installer_scripts_are_untouched_against_the_base_commit(self):
        found = self.git("rev-parse", "--verify", "--quiet", f"{BASE_COMMIT}^{{commit}}")
        self.assertEqual(found.returncode, 0, f"o commit base {BASE_COMMIT} não existe neste clone (faça um fetch completo)")
        diff = self.git("diff", "--stat", BASE_COMMIT, "--", "instalar.sh", "desinstalar.sh")
        self.assertEqual(diff.returncode, 0, diff.stderr)
        self.assertEqual(diff.stdout.strip(), "")

    def test_the_guard_above_is_not_vacuous(self):
        """O mesmo comando de diff acusa mudança quando há mudança (prova de que o teste enxerga)."""
        probe = self.git("diff", "--stat", BASE_COMMIT, "--", "omarvox/guard.py")
        self.assertEqual(probe.returncode, 0)
        self.assertIn("guard.py", probe.stdout)  # o guard.py mudou neste PR

    def test_ttl_clock_skew(self):
        self.ask(cmd("ls"))
        created = self.pending()["criado"]
        pending = self.pending()
        cases = [  # (agora - criado, esperado)
            (-4.0, None), (-5.0, None), (-5.1, "adulterado"), (-60.0, "adulterado"),   # relógio para trás/criado no futuro
            (0.0, None), (119.9, None), (120.0, None), (120.1, "expirado"), (3600.0, "expirado"),
        ]
        for delta, expected in cases:
            with self.subTest(delta=delta):
                actions, problem = confirmacao.verify(pending, now=created + delta)
                self.assertEqual(problem, expected)
                self.assertEqual(actions is not None, expected is None)

    def test_clock_jump_forward_and_backward_through_confirm(self):
        self.ask(cmd("ls"))
        created = self.pending()["criado"]
        with mock.patch.object(confirmacao.time, "time", return_value=created + 7200):  # relógio saltou 2 h
            self.assertEqual(pipeline.confirm(), pipeline.REFUSED)
        self.assert_refused("expired")
        self.ask(cmd("ls"))
        created = self.pending()["criado"]
        with mock.patch.object(confirmacao.time, "time", return_value=created - 3600):  # relógio voltou 1 h
            self.assertEqual(pipeline.confirm(), pipeline.REFUSED)
        self.assert_refused("tampered")
        self.ask(cmd("ls"))
        created = self.pending()["criado"]
        code = self.pending()["sha256"][:confirmacao.MIN_PROOF]
        with mock.patch.object(confirmacao.time, "time", return_value=created - 2):  # ajuste fino de NTP
            self.assertEqual(pipeline.confirm(proof=code), pipeline.OK)


# ---------------------------------------------------------------- 14) fala e texto: um turno por vez
RACE_LAUNCHER = """
import os, runpy, sys, time
sys.path.insert(0, {root!r})
from omarvox import agent, audio, pipeline
def no_ai(*a, **k):
    raise agent.AgentError("sem IA no teste")
agent.plan_with_fallback = no_ai          # "sim" sem plano pendente nunca chama a IA de verdade
from omarvox import confirmacao
_verify = confirmacao.verify
def slow_verify(*a, **k):                 # alarga a janela entre ler/conferir o pending e apagá-lo:
    result = _verify(*a, **k)             # sem o lock, os três processos executariam o comando
    time.sleep(0.4)
    return result
confirmacao.verify = slow_verify
audio.transcribe = lambda path: "sim"     # a fala já transcrita
while not os.path.exists({go!r}):
    time.sleep(0.002)
mode = sys.argv[1]
if mode == "voz":
    pipeline.process_recording()
else:
    sys.argv = [{cli!r}] + sys.argv[2:]
    runpy.run_path({cli!r}, run_name="__main__")
"""


class VoiceTextRaceTest(unittest.TestCase):
    """O "sim" por voz, o `omarvox texto sim` e o `omarvox confirmar` disputam o MESMO plano
    pendente, em processos reais: o comando tem de rodar exatamente uma vez."""

    ROUNDS = 3

    def one_round(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "run"
        (run / "omarvox").mkdir(parents=True, mode=0o700)
        run.chmod(0o700)
        counter, go = tmp / "ran.log", tmp / "go"
        action = cmd(f"echo ran >> {counter}; sleep 1", "x")
        pending = confirmacao.new_pending({"resposta": "ok", "pergunta": None, "acoes": [action]}, "pedido")
        fd = os.open(run / "omarvox" / "pending.json", os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump(pending, handle)
        (run / "omarvox" / "gravacao.wav").write_bytes(b"RIFF")  # o que a voz teria gravado
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "XDG_RUNTIME_DIR": str(run),
               "XDG_STATE_HOME": str(tmp / "st"), "XDG_CONFIG_HOME": str(tmp / "cfg"), "OMARVOX_LANGUAGE": "pt-BR"}
        script = RACE_LAUNCHER.format(root=str(ROOT), go=str(go), cli=str(ROOT / "bin" / "omarvox"))
        code = pending["sha256"][:confirmacao.MIN_PROOF]
        procs = [subprocess.Popen([sys.executable, "-I", "-c", script, *args], env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for args in (("voz",), ("texto", "texto", "sim"),
                              ("confirmar", "confirmar", "--hash", code),
                              ("confirmar", "confirmar", "--hash", code))]
        time.sleep(0.6)  # todos já importaram e esperam o sinal
        go.touch()
        results = []
        for proc in procs:
            out, err = proc.communicate(timeout=60)
            results.append((proc.returncode, err))
        return tmp, env, code, counter, results

    def test_at_most_one_executes_and_voice_never_does(self):
        for _ in range(self.ROUNDS):
            tmp, env, code, counter, results = self.one_round()
            for ret, err in results:
                self.assertNotIn("Traceback", err)
                self.assertIn(ret, (0, pipeline.WAITING, pipeline.BUSY, pipeline.NOTHING), results)
            ran_count = counter.read_text().count("ran") if counter.exists() else 0
            self.assertIn(ran_count, (0, 1), results)
            if ran_count == 0:
                # voz ou texto venceu o lock e recusou executar; confirmar --hash depois executa 1x
                self.assertTrue((tmp / "run" / "omarvox" / "pending.json").exists())
                res = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "omarvox"),
                                      "confirmar", "--hash", code], env=env,
                                     capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(counter.read_text().count("ran"), 1)
            self.assertFalse((tmp / "run" / "omarvox" / "pending.json").exists())
            self.assertFalse((tmp / "run" / "omarvox" / "pipeline.pid").exists())
            state_file = json.loads((tmp / "run" / "omarvox" / "state.json").read_text())
            self.assertEqual(state_file["fase"], "concluido")
            self.assertFalse((tmp / "run" / "omarvox" / "gravacao.wav").exists())

    def test_voice_that_loses_the_lock_runs_nothing_and_touches_nothing(self):
        self.assertIn("process_recording", (ROOT / "omarvox" / "pipeline.py").read_text())
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            with patched_runtime(tmp):
                ran = []
                with mock.patch.object(executor, "run", side_effect=lambda a: ran.append(a) or ""), \
                        mock.patch.object(pipeline, "notify"):
                    pending = confirmacao.new_pending(self_plan(cmd("ls")), "pedido")
                    state.save_pending(pending)
                    state.write(state.CONFIRM, "Confirma?", "pedido")
                    before = (paths.STATE_FILE.read_text(), paths.PENDING_FILE.read_text())
                    paths.WAV_FILE.write_bytes(b"RIFF")
                    with pipeline._Lock() as owner, \
                            mock.patch.object(pipeline.audio, "transcribe") as transcribe, \
                            mock.patch.object(pipeline, "handle_text") as handle:
                        self.assertTrue(owner)
                        pipeline.process_recording()
                    transcribe.assert_not_called()
                    handle.assert_not_called()
                    self.assertEqual(ran, [])
                    self.assertEqual((paths.STATE_FILE.read_text(), paths.PENDING_FILE.read_text()), before)
                    self.assertFalse(paths.WAV_FILE.exists())  # o áudio de quem perdeu não fica no disco
                    events = [json.loads(line) for line in paths.LOG_FILE.read_text().splitlines()]
                    self.assertEqual([(e["evento"], e["origem"]) for e in events], [("ocupado", "voz")])


def self_plan(*actions):
    return {"resposta": "ok", "pergunta": None, "acoes": list(actions)}


class patched_runtime:
    """Aponta paths para uma pasta temporária (como o Base, mas como gerenciador de contexto)."""

    def __init__(self, tmp):
        from test_confirmacao import patched
        self.patch = patched(tmp)

    def __enter__(self):
        self.patch.start()

    def __exit__(self, *exc):
        self.patch.stop()


# ---------------------------------------------------------------- 15) lock inutilizável
class LockUnusableTest(Base):
    def last_event(self):
        return self.events()[-1]

    def test_symlinked_lock_file_is_not_acquired_and_nothing_is_touched(self):
        target = self.tmp / "alvo.lock"
        target.write_text("intacto")
        paths.LOCK_FILE.symlink_to(target)
        paths.PIPELINE_PID.write_text("4242")  # pid de um dono qualquer
        with pipeline._Lock() as acquired:
            self.assertFalse(acquired)
        self.assertEqual(target.read_text(), "intacto")
        self.assertEqual(paths.PIPELINE_PID.read_text(), "4242")  # ninguém apagou o pid
        self.assertEqual(self.last_event()["evento"], "lock-indisponivel")
        self.assertEqual(self.last_event()["motivo"], "ELOOP")

    def test_text_and_confirm_run_nothing_and_confirm_reports_busy(self):
        paths.LOCK_FILE.symlink_to(self.tmp / "alvo.lock")
        self.ask(cmd("ls"))
        pipeline.text("sim")                                      # `texto` ocupado não faz nada (como antes)
        self.assertEqual(pipeline.confirm_locked(), pipeline.BUSY)
        self.assertEqual(self.ran, [])
        self.assertIsNotNone(state.load_pending())  # o plano continua esperando

    def test_other_unusable_locks_do_not_raise(self):
        paths.LOCK_FILE.mkdir()  # é uma pasta: EISDIR
        with pipeline._Lock() as acquired:
            self.assertFalse(acquired)
        self.assertEqual(self.last_event()["motivo"], "EISDIR")
        paths.LOCK_FILE.rmdir()
        if os.geteuid() != 0:  # root abre qualquer coisa
            paths.LOCK_FILE.write_text("")
            paths.LOCK_FILE.chmod(0o000)
            with pipeline._Lock() as acquired:
                self.assertFalse(acquired)
            self.assertEqual(self.last_event()["motivo"], "EACCES")
            paths.LOCK_FILE.chmod(0o600)

    def test_pid_file_that_cannot_be_written_releases_the_lock(self):
        paths.PIPELINE_PID.mkdir()  # write_text falha com EISDIR depois de ter o flock
        with pipeline._Lock() as acquired:
            self.assertFalse(acquired)
        self.assertEqual(self.last_event()["evento"], "lock-indisponivel")
        probe = os.open(paths.LOCK_FILE, os.O_WRONLY)
        try:
            import fcntl
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)  # não ficou preso
        finally:
            os.close(probe)
        self.assertTrue(paths.PIPELINE_PID.is_dir())  # e o que não era dele não foi mexido

    def test_runtime_dir_refused_means_not_acquired_without_raising(self):
        with mock.patch.object(paths, "ensure_dirs", side_effect=PermissionError("pasta não é sua")):
            with pipeline._Lock() as acquired:
                self.assertFalse(acquired)

    def test_the_owner_still_wins_normally(self):
        with pipeline._Lock() as acquired:
            self.assertTrue(acquired)
        self.assertFalse(paths.PIPELINE_PID.exists())

    def test_cli_confirmar_with_a_symlinked_lock_exits_5_without_traceback(self):
        base = Path(tempfile.mkdtemp())
        run = base / "run"
        (run / "omarvox").mkdir(parents=True, mode=0o700)
        run.chmod(0o700)
        (run / "omarvox" / "pipeline.lock").symlink_to(base / "alvo.lock")
        env = {"PATH": os.environ["PATH"], "HOME": str(base), "XDG_RUNTIME_DIR": str(run),
               "XDG_STATE_HOME": str(base / "st"), "XDG_CONFIG_HOME": str(base / "cfg"), "OMARVOX_LANGUAGE": "pt-BR"}
        result = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "omarvox"), "confirmar"], env=env,
                                capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, pipeline.BUSY)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("lock", result.stderr)
        self.assertFalse((base / "alvo.lock").exists())


# ---------------------------------------------------------------- 16) histórico inutilizável
class LogNeverBreaksTheTurnTest(Base):
    SECRET_COMMAND = "echo segredo-do-comando-123"

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(pipeline, "_LOG_WARNED", False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.target = self.tmp / "alvo.txt"
        self.target.write_text("intacto")
        paths.LOG_FILE.symlink_to(self.target)

    def notifications(self):
        return pipeline.notify.call_args_list

    def test_symlinked_history_does_not_raise_and_is_not_followed(self):
        self.assertFalse(pipeline.log("x", ouvido=self.SECRET_COMMAND))
        self.assertEqual(self.target.read_text(), "intacto")

    def test_one_warning_only_and_it_never_exposes_the_command(self):
        for _ in range(4):
            pipeline.log("x", ouvido=self.SECRET_COMMAND, acoes=[cmd(self.SECRET_COMMAND)])
        self.assertEqual(len(self.notifications()), 1)
        title, body = self.notifications()[0].args
        self.assertNotIn("segredo", title + body)
        self.assertIn("ELOOP", body)
        self.assertIn("histórico", title)

    def test_the_warning_is_once_per_session_even_across_processes(self):
        pipeline.log("x")
        with mock.patch.object(pipeline, "_LOG_WARNED", False):  # "outro processo" da mesma sessão
            pipeline.log("y")
        self.assertEqual(len(self.notifications()), 1)
        self.assertTrue((paths.RUNTIME / "log-falhou").exists())

    def test_it_warns_again_after_the_history_recovers_and_breaks_again(self):
        pipeline.log("x")
        paths.LOG_FILE.unlink()
        self.assertTrue(pipeline.log("ok"))                       # voltou a gravar
        self.assertFalse((paths.RUNTIME / "log-falhou").exists())
        paths.LOG_FILE.unlink()
        paths.LOG_FILE.symlink_to(self.target)
        with mock.patch.object(pipeline, "_LOG_WARNED", False):
            pipeline.log("z")
        self.assertEqual(len(self.notifications()), 2)

    def test_missing_notify_send_is_not_fatal(self):
        pipeline.notify.side_effect = FileNotFoundError("notify-send")
        self.assertFalse(pipeline.log("x"))

    def test_unwritable_history_file_also_does_not_raise(self):
        if os.geteuid() == 0:
            self.skipTest("root escreve em tudo")
        paths.LOG_FILE.unlink()
        paths.LOG_FILE.write_text("")
        paths.LOG_FILE.chmod(0o400)
        self.assertFalse(pipeline.log("x"))
        paths.LOG_FILE.chmod(0o600)

    def test_a_whole_turn_goes_on_with_a_broken_history(self):
        action = cmd(self.SECRET_COMMAND, "x")
        self.ask(action)
        self.assertEqual(state.read()["fase"], "confirmar")      # o pedido de confirmação saiu
        self.assertIsNotNone(state.load_pending())
        self.assertEqual(pipeline.confirm(proof=self.pending()["sha256"][:confirmacao.MIN_PROOF]), pipeline.OK)
        self.assertEqual(self.ran, [action])                       # e a confirmação executou
        self.assertEqual(state.read()["fase"], "concluido")
        self.assertEqual(self.target.read_text(), "intacto")
        self.assertEqual(len(self.notifications()), 1)
        for call in self.notifications():
            self.assertNotIn("segredo", " ".join(call.args))

    def test_refusals_and_blocks_also_survive(self):
        self.ask(cmd("sudo reboot"))
        self.assertEqual(state.read()["fase"], "erro")
        self.ask(cmd("ls"))
        data = self.pending()
        data["plano"]["acoes"][0]["cmd"] = "id"
        self.write_pending(data)
        self.assertEqual(pipeline.confirm(), pipeline.REFUSED)    # recusa que registra no histórico
        self.assertEqual(self.ran, [])


class DocsRound2Test(unittest.TestCase):
    def test_readmes_document_the_exit_codes_the_digest_and_the_limits(self):
        for name, phrase in (("README.md", "whole-phrase"), ("README.pt-BR.md", "frase inteira")):
            text = (ROOT / name).read_text()
            for code in range(8):
                self.assertRegex(text, rf"\| `{code}` \|", (name, code))
            for fragment in ("O_NOFOLLOW", "nonce", "criado", "12", "OMARVOX_EXECUTANDO", "punycode", "xn--",
                             "pendente", "--hash", phrase):
                self.assertIn(fragment, text, (name, fragment))
            self.assertNotIn("hash of the actions", text)
        self.assertIn("obfuscation", (ROOT / "README.md").read_text())
        self.assertIn("ofuscação", (ROOT / "README.pt-BR.md").read_text())
        self.assertIn("one turn at a time", (ROOT / "README.md").read_text().lower())
        self.assertIn("um turno por vez", (ROOT / "README.pt-BR.md").read_text().lower())
        self.assertIn("discards the plan", (ROOT / "README.md").read_text())
        self.assertIn("descarta o plano", (ROOT / "README.pt-BR.md").read_text())


# ---------------------------------------------------------------- 17) vínculo estrito por hash + bloqueio de confirmação por voz
class TrustedConfirmationHardeningTest(Base):
    def test_short_command_requires_exact_hash_proof(self):
        self.ask(cmd("ls"))
        code = state.read()["confirm_hash"]
        self.assertEqual(len(code), confirmacao.MIN_PROOF)
        self.assertEqual(pipeline.confirm(), pipeline.WAITING)
        self.assertEqual(pipeline.confirm(proof=code[:6]), pipeline.WAITING)
        self.assertEqual(self.ran, [])
        self.assertEqual(pipeline.confirm(proof=code), pipeline.OK)
        self.assertEqual(len(self.ran), 1)

    def test_mismatched_hash_refuses_and_runs_nothing(self):
        self.ask(cmd("ls"))
        wrong = "f" * confirmacao.MIN_PROOF
        if wrong == state.read()["confirm_hash"]:
            wrong = "0" * confirmacao.MIN_PROOF
        self.assertEqual(pipeline.confirm(proof=wrong), pipeline.REFUSED)
        self.assertEqual(self.ran, [])
        self.assertIsNone(state.load_pending())

    def test_voice_and_text_yes_cannot_confirm_shell(self):
        self.ask(cmd("ls"))
        for origin in ("voz", "texto"):
            self.assertEqual(pipeline.handle_text("sim", origin=origin), pipeline.WAITING)
        self.assertEqual(self.ran, [])
        self.assertEqual(state.read()["fase"], state.CONFIRM)
        self.assertIsNotNone(state.load_pending())

    def test_escuta_waiting_answer_only_accepts_ask_never_confirm(self):
        from omarvox import escuta
        listener = escuta.Listener()
        now_ms = int(time.time() * 1000)
        with mock.patch.object(escuta.state, "read", return_value={"fase": state.ASK, "seq": now_ms}):
            self.assertTrue(listener.waiting_answer())
        with mock.patch.object(escuta.state, "read", return_value={"fase": state.CONFIRM, "seq": now_ms}):
            self.assertFalse(listener.waiting_answer())

    def test_more_than_8_actions_is_treated_as_long(self):
        actions = [cmd(f"echo {i}") for i in range(9)]
        self.assertTrue(confirmacao.is_long(actions))
        self.ask(*actions)
        self.assertIn("omarvox pendente", state.read()["mensagem"])

    def test_qml_binds_click_handler_to_confirm_hash(self):
        qml_service = (ROOT / "Service.qml").read_text()
        qml_state = (ROOT / "OmarvoxState.qml").read_text()
        self.assertIn("confirmHash", qml_state)
        self.assertIn("confirmOverlayAllowed", qml_state)
        self.assertIn("confirmLong", qml_state)
        self.assertIn("hiddenActions", qml_state)
        self.assertIn('omarvox.run(["confirmar", "--hash", omarvox.confirmHash, "--overlay"])', qml_service)
        self.assertIn('omarvox.confirmOverlayAllowed && !root.hasLongCommand && omarvox.confirmHash !== ""', qml_service)


# ---------------------------------------------------------------- 18) elegibilidade do botão sobre o plano completo
class FullPlanOverlayEligibilityTest(Base):
    def non_shell_actions(self, count):
        return [{"tipo": "abrir_app", "app": f"app-{i}"} for i in range(count)]

    def test_more_than_8_actions_with_non_shell_prefix_hides_shell_from_overlay_button(self):
        hidden_shell = cmd("rm -rf ~/nao-mostrado")
        actions = self.non_shell_actions(confirmacao.SHOW_ACTIONS) + [hidden_shell]
        self.assertTrue(confirmacao.is_long(actions))
        self.assertTrue(confirmacao.has_hidden_actions(actions))
        self.assertEqual(confirmacao.hidden_actions_count(actions), 1)
        self.assertFalse(confirmacao.overlay_allowed(actions))

        self.ask(*actions)
        st = state.read()
        code = confirmacao.code_of(self.pending())
        self.assertEqual(st["fase"], state.CONFIRM)
        self.assertFalse(st["confirm_overlay"])
        self.assertTrue(st["confirm_longo"])
        self.assertEqual(st["acoes_total"], 9)
        self.assertEqual(st["acoes_ocultas"], 1)
        self.assertEqual(st["confirm_hash"], "")
        self.assertIn("omarvox pendente", st["mensagem"])
        self.assertIn(f"omarvox confirmar --hash {code}", st["mensagem"])
        self.assertNotIn("\n", st["mensagem"])
        # Até as 8 primeiras ações (não-shell) carregam longo=True do plano completo.
        self.assertTrue(all(view["longo"] is True for view in st["acoes"]))

        # Defesa em profundidade no backend: com MAX_ACTIONS=8 o schema recusa (>8),
        # e mesmo se MAX_ACTIONS permitir >8 ações, o overlay continua bloqueado (WAITING).
        with mock.patch.object(agent, "MAX_ACTIONS", 10):
            self.assertEqual(pipeline.confirm(proof=code, from_overlay=True), pipeline.WAITING)
            self.assertEqual(self.ran, [])
            self.assertIsNotNone(state.load_pending())
            self.assertIn("confirmacao-overlay-bloqueada", [e["evento"] for e in self.events()])
            self.assertFalse(state.read()["confirm_overlay"])
            self.assertEqual(state.read()["confirm_hash"], "")

            # Voz "sim" tampouco vaza confirm_hash ou habilita overlay.
            self.assertEqual(pipeline.handle_text("sim", origin="voz"), pipeline.WAITING)
            self.assertFalse(state.read()["confirm_overlay"])
            self.assertEqual(state.read()["confirm_hash"], "")
            self.assertIn("omarvox pendente", state.read()["mensagem"])

            # state.refresh preserva os flags de bloqueio do overlay.
            state.refresh()
            refreshed = state.read()
            self.assertFalse(refreshed["confirm_overlay"])
            self.assertTrue(refreshed["confirm_longo"])
            self.assertEqual(refreshed["acoes_total"], 9)
            self.assertEqual(refreshed["acoes_ocultas"], 1)
            self.assertEqual(refreshed["confirm_hash"], "")

            # Revisão completa em `omarvox pendente` exibe a 9ª ação shell, e confirmação no terminal funciona.
            info = confirmacao.detail(*state.read_pending())
            self.assertEqual(len(info["acoes"]), 9)
            self.assertEqual(info["acoes"][8]["comando"], hidden_shell["cmd"])
            self.assertEqual(pipeline.confirm(proof=code, from_overlay=False), pipeline.OK)
            self.assertEqual(self.ran, actions)

        # Sem expandir MAX_ACTIONS, um pending com 9 ações é recusado pelo esquema já na verificação.
        self.ran.clear()
        self.ask(*actions)
        self.assertEqual(pipeline.confirm(proof=confirmacao.code_of(self.pending()), from_overlay=True),
                         pipeline.REFUSED)
        self.assertEqual(self.ran, [])

    def test_exact_8_actions_with_short_shell_stays_eligible_for_overlay(self):
        actions = self.non_shell_actions(confirmacao.SHOW_ACTIONS - 1) + [cmd("ls")]
        self.assertFalse(confirmacao.is_long(actions))
        self.assertFalse(confirmacao.has_hidden_actions(actions))
        self.assertTrue(confirmacao.overlay_allowed(actions))

        self.ask(*actions)
        st = state.read()
        code = confirmacao.code_of(self.pending())
        self.assertTrue(st["confirm_overlay"])
        self.assertFalse(st["confirm_longo"])
        self.assertEqual(st["acoes_total"], 8)
        self.assertEqual(st["acoes_ocultas"], 0)
        self.assertEqual(st["confirm_hash"], code)

        self.assertEqual(pipeline.confirm(proof=code, from_overlay=True), pipeline.OK)
        self.assertEqual(self.ran, actions)

    def test_long_single_command_blocks_overlay_confirmation_even_with_valid_hash(self):
        action = cmd("echo " + "x" * (confirmacao.SHOW_LIMIT + 10))
        self.ask(action)
        code = confirmacao.code_of(self.pending())
        st = state.read()
        self.assertFalse(st["confirm_overlay"])
        self.assertTrue(st["confirm_longo"])
        self.assertEqual(st["confirm_hash"], "")

        self.assertEqual(pipeline.confirm(proof=code, from_overlay=True), pipeline.WAITING)
        self.assertEqual(self.ran, [])
        self.assertEqual(pipeline.confirm(proof=code, from_overlay=False), pipeline.OK)
        self.assertEqual(self.ran, [action])

    def test_cli_overlay_flag_blocks_non_eligible_plan_and_allows_terminal_confirm(self):
        base = Path(tempfile.mkdtemp())
        run_dir = base / "run"
        folder = run_dir / "omarvox"
        folder.mkdir(parents=True, mode=0o700)
        run_dir.chmod(0o700)
        env = {"PATH": os.environ["PATH"], "HOME": str(base), "XDG_RUNTIME_DIR": str(run_dir),
               "XDG_STATE_HOME": str(base / "st"), "XDG_CONFIG_HOME": str(base / "cfg"),
               "OMARVOX_LANGUAGE": "pt-BR"}

        def save_pending(actions):
            pending = confirmacao.new_pending({"resposta": "ok", "pergunta": None, "acoes": actions}, "pedido")
            fd = os.open(folder / "pending.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                json.dump(pending, handle)
            return pending["sha256"][:confirmacao.MIN_PROOF]

        def cli(*args):
            return subprocess.run([sys.executable, "-B", str(ROOT / "bin" / "omarvox"), *args],
                                  capture_output=True, text=True, env=env, timeout=60, stdin=subprocess.DEVNULL)

        # 1) Plano longo válido (<=8 ações, comando >200 chars): --overlay bloqueia (WAITING), terminal executa (OK)
        code = save_pending([cmd("echo " + "x" * (confirmacao.SHOW_LIMIT + 10))])
        self.assertEqual(cli("confirmar", "--overlay", "--overlay").returncode, pipeline.USAGE)
        blocked = cli("confirmar", "--hash", code, "--overlay")
        self.assertEqual(blocked.returncode, pipeline.WAITING)
        self.assertIn("omarvox pendente", blocked.stderr)
        self.assertTrue((folder / "pending.json").exists())
        st = json.loads((folder / "state.json").read_text())
        self.assertFalse(st["confirm_overlay"])
        self.assertEqual(st["confirm_hash"], "")
        self.assertEqual(cli("confirmar", "--hash", code).returncode, pipeline.OK)
        self.assertFalse((folder / "pending.json").exists())

        # 2) Plano com 9 ações (8 não-shell + 1 shell oculta): --overlay recusa e nada executa
        actions = [{"tipo": "abrir_url", "url": f"https://example.com/{i}"} for i in range(8)] + [cmd("echo oculto")]
        code9 = save_pending(actions)
        refused = cli("confirmar", "--hash", code9, "--overlay")
        self.assertEqual(refused.returncode, pipeline.REFUSED)
        self.assertFalse((folder / "pending.json").exists())


if __name__ == "__main__":
    unittest.main()
