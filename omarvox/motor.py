"""Motor quente: deixa o provedor de IA já carregado para responder rápido.

Abrir uma CLI de IA custa segundos (Node/Go subindo, login, configuração). O
motor roda como serviço (`omarvox motor`, omarvox-motor.service) e atende pedidos
por um socket Unix:

- Claude e Antigravity: mantém UM processo novo já aberto em modo stream-json,
  esperando o pedido. Cada pedido usa esse processo e o encerra; o próximo já
  abre em segundo plano. Assim não acumula conversa entre pedidos.
- OpenCode: mantém `opencode serve` e usa a rota `generate` (texto puro, sem
  agente nem ferramentas).
- Os outros provedores ficam no modo frio (uma CLI por pedido).

A parte fixa do prompt vai como prompt de sistema na abertura, para o
provedor reaproveitar o cache dela.

Protocolo: uma linha JSON {"provedor", "modelo", "contexto", "pedido"} e uma
linha JSON de volta {"ok": true, "texto": "..."} ou {"ok": false, "erro", "codigo"}.
"""

import base64
import json
import os
import secrets
import selectors
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.request

from . import consumo, paths

SOCKET = paths.RUNTIME / "motor.sock"
WARM = ("claude", "antigravity", "opencode")


class MotorError(Exception):
    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


def _read_until_result(proc, deadline, is_result):
    """Lê eventos JSON da saída até o evento final (ou o prazo)."""
    selector = selectors.DefaultSelector()
    selector.register(proc.stdout, selectors.EVENT_READ)
    buffer = b""
    fd = proc.stdout.fileno()
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise MotorError("timeout", "timeout")
        if not selector.select(timeout=min(left, 1.0)):
            continue
        chunk = os.read(fd, 65536)
        if not chunk:
            raise MotorError("o processo da IA saiu antes de responder")
        buffer += chunk
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            try:
                event = json.loads(line)
            except ValueError:
                continue
            found = is_result(event)
            if found is not None:
                return found


class _PreSpawned:
    """Um processo stream-json pré-aberto por vez (Claude ou Antigravity)."""

    def __init__(self, provider, model, context):
        self.provider, self.model, self.context = provider, model, context
        self.workdir = tempfile.mkdtemp(prefix="omarvox-motor-", dir=paths.RUNTIME)
        self.lock = threading.Lock()
        self.proc = None
        self._spawn()

    def _argv(self):
        if self.provider == "claude":
            argv = ["claude", "-p", "--setting-sources", "project", "--strict-mcp-config", "--tools", "",
                    "--no-session-persistence", "--effort", "low", "--input-format", "stream-json",
                    "--output-format", "stream-json", "--verbose", "--append-system-prompt", self.context]
            return argv + (["--model", self.model] if self.model else [])
        argv = ["agy", "--mode", "plan", "--sandbox", "--input-format", "stream-json",
                "--output-format", "stream-json"]
        return argv + (["--model", self.model] if self.model else []) + ["-p="]

    def _spawn(self):
        self.proc = subprocess.Popen(self._argv(), cwd=self.workdir, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)

    def _message(self, request):
        if self.provider == "claude":
            return {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": request}]}}
        # Antigravity não aceita prompt de sistema: o contexto vai junto do pedido.
        return {"event": "user", "message": {"content": self.context + "\n\n" + request}}

    def _result(self, event):
        if self.provider == "claude" and event.get("type") == "result":
            if event.get("is_error"):
                raise MotorError(str(event.get("result") or "erro")[:200])
            return str(event.get("result") or ""), consumo.from_claude(event)
        if self.provider == "antigravity" and event.get("event") == "result":
            result = event.get("result") or {}
            if result.get("status") != "SUCCESS":
                raise MotorError(str(result.get("error") or "erro")[:200])
            return str(result.get("response") or ""), consumo.from_antigravity(result)
        return None

    def ask(self, request, timeout):
        with self.lock:
            proc = self.proc
            # O próximo já começa a abrir enquanto este responde (o Popen volta
            # na hora; quem demora é o processo filho subindo).
            self._spawn()
        try:
            if proc.poll() is not None:
                raise MotorError("o processo pré-aberto morreu")
            proc.stdin.write((json.dumps(self._message(request)) + "\n").encode())
            proc.stdin.flush()
            return _read_until_result(proc, time.monotonic() + timeout, self._result)
        finally:
            _kill(proc)

    def close(self):
        with self.lock:
            if self.proc:
                _kill(self.proc)


class _OpenCodeServer:
    """`opencode serve` com senha aleatória; cada pedido numa sessão nova."""

    def __init__(self, model, context):
        self.model, self.context = model, context
        self.password = secrets.token_hex(16)
        self.port = _free_port()
        env = dict(os.environ, OPENCODE_SERVER_PASSWORD=self.password)
        self.proc = subprocess.Popen(["opencode", "serve", "--hostname", "127.0.0.1", "--port", str(self.port)],
                                     env=env, cwd=paths.RUNTIME, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.auth = "Basic " + base64.b64encode(f"opencode:{self.password}".encode()).decode()

    def _call(self, method, path, body=None, timeout=10):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "Authorization": self.auth})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(4_000_000) or b"null")

    def ask(self, request, timeout):
        deadline = time.monotonic() + timeout
        while True:  # o servidor pode estar subindo ainda
            try:
                session = self._call("POST", "/api/session", {})["data"]["id"]
                break
            except OSError:
                if time.monotonic() > deadline or self.proc.poll() is not None:
                    raise MotorError("o servidor do OpenCode não respondeu")
                time.sleep(0.2)
        if self.model and "/" in self.model:
            provider_id, model_id = self.model.split("/", 1)
            self._call("POST", f"/api/session/{session}/model",
                       {"model": {"providerID": provider_id, "id": model_id}})
        try:
            reply = self._call("POST", f"/api/session/{session}/generate",
                               {"prompt": self.context + "\n\n" + request},
                               timeout=max(1, deadline - time.monotonic()))
            data = reply.get("data") or {}
            return str(data.get("text") or ""), consumo.from_opencode(data)
        except OSError as exc:
            raise MotorError(f"OpenCode: {str(exc)[:160]}") from exc
        finally:
            try:
                self._call("DELETE", f"/api/session/{session}")
            except OSError:
                pass

    def close(self):
        _kill(self.proc)


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _kill(proc):
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, 15)
        except (ProcessLookupError, PermissionError):
            proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


class Engines:
    """Um motor por vez: o do provedor/modelo/contexto do último pedido."""

    def __init__(self):
        self.lock = threading.Lock()
        self.key = None
        self.engine = None

    def get(self, provider, model, context):
        key = (provider, model, context)
        with self.lock:
            if self.key != key:
                if self.engine:
                    self.engine.close()
                self.engine = (_OpenCodeServer(model, context) if provider == "opencode"
                               else _PreSpawned(provider, model, context))
                self.key = key
            return self.engine

    def close(self):
        with self.lock:
            if self.engine:
                self.engine.close()


def serve():
    """Processo `omarvox motor`: socket Unix atendendo pedidos de plano."""
    from . import agent, config  # import tardio: agent importa este módulo
    paths.ensure_dirs()
    SOCKET.unlink(missing_ok=True)
    engines = Engines()

    def prewarm():
        cfg = config.load()
        if cfg["provedor"] in WARM:
            engines.get(cfg["provedor"], cfg["modelos"].get(cfg["provedor"]) or "", agent.static_context())

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                ask = json.loads(self.rfile.readline())
                if ask.get("aquecer"):
                    prewarm()
                    reply = {"ok": True, "texto": ""}
                else:
                    engine = engines.get(ask["provedor"], ask.get("modelo") or "", ask["contexto"])
                    text, usage = engine.ask(ask["pedido"], float(ask.get("tempo", 90)))
                    reply = {"ok": True, "texto": text, "consumo": usage}
            except MotorError as exc:
                reply = {"ok": False, "erro": str(exc), "codigo": exc.code}
            except (ValueError, KeyError, OSError) as exc:
                reply = {"ok": False, "erro": str(exc)[:200], "codigo": "failed"}
            self.wfile.write((json.dumps(reply) + "\n").encode())

    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    server = Server(str(SOCKET), Handler)
    os.chmod(SOCKET, 0o600)
    threading.Thread(target=prewarm, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        engines.close()
        SOCKET.unlink(missing_ok=True)


def warm_up():
    """Pede ao motor para já carregar o provedor configurado (após trocar)."""
    if not SOCKET.exists():
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(str(SOCKET))
            client.sendall(b'{"aquecer": true}\n')
            client.recv(1024)
    except OSError:
        pass


def ask(provider, model, context, request, timeout):
    """(texto, consumo) do motor, ou None se ele não estiver rodando (o chamador cai no modo frio)."""
    if provider not in WARM or not SOCKET.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout + 15)
            client.connect(str(SOCKET))
            client.sendall((json.dumps({"provedor": provider, "modelo": model, "contexto": context,
                                        "pedido": request, "tempo": timeout}) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                chunk = client.recv(65536)
                if not chunk:
                    break
                data += chunk
    except OSError:
        return None
    reply = json.loads(data or b"{}")
    if reply.get("ok"):
        return reply.get("texto", ""), reply.get("consumo")
    raise MotorError(reply.get("erro") or "o motor falhou", reply.get("codigo") or "failed")
