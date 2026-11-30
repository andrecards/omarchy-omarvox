# Marque — voice assistant for Omarchy

**English** · [Português (Brasil)](README.pt-BR.md)

Say **“Omarchy, open the calculator”** (or press **Super + F11** and speak) and
Omarchy does it. It stops listening by itself when you stop talking. Simple commands run instantly on your machine; anything else
goes to the AI provider you pick — Claude Code, Antigravity, OpenCode, Codex,
Gemini, Oh My Pi, Pi or a local model — behind a safety guard that blocks root
and asks before anything risky.

The interface follows Omarchy's language (Setup › Region › Language): English
by default, Brazilian Portuguese included, more languages are one JSON file each.

## What you see

- **Bar icon** (󰗋): click for the panel, right-click to talk right away.
- **Panel**: wake-word switch, a big *Talk now* button, every AI provider found
  on the machine with its status (ready + latency, *sign in needed*, *broken
  install*…), a *Test* button that checks them for real, and history.
- **Token meter** (󰄨): tokens spent per provider and model, today or in total
  (input, output, cache, requests, and cost in US$ when the provider reports it,
  as Claude does), with a reset button. Also `marque consumo`.
- **Settings page** (gear): wake names (Omarchy, Archy, Marque), show or hide
  each provider, and pick each provider's model from a list — no config file needed.
- **Toast** in the notification corner: one short line (*Thinking with
  Claude…*, *It's 14:05*). Click it to expand the details and the
  *Confirm / Cancel / Answer* buttons.

## How it works

```
wake name "Omarchy, …" ─┐
Super + F11 (press) ────┼─> record until you stop talking ─> transcribe (Hex, local)
right-click / Talk now ─┘            │
                                 ▼
            fast path (open/close apps, volume, brightness, lock, search, time…)
                                 │ no match
                                 ▼
            AI provider (no tools, read-only) ─> JSON plan
                                 ▼
            guard: safe → run · command → run + notify · risky → confirm · blocked → refuse
```

- The AI **never executes anything**. It runs with tools disabled or read-only
  (`claude --tools ""`, `agy --mode plan --sandbox`, `codex --sandbox read-only`,
  `opencode --agent plan`, `omp/pi --no-tools`) and only returns a JSON plan.
  No provider is ever started with `--yolo` or bypassed permissions (tested).
- **Warm engine** (`marque-motor.service`): the chosen provider is kept loaded
  and waiting, so a request skips the CLI start-up. Measured end to end:
  Claude ~3.3 s → ~2.1 s, OpenCode ~6.9 s → ~2.4–4.6 s, Antigravity ~9.5 s → ~4.9 s.
  Claude and Antigravity keep one fresh pre-opened process per request (no
  conversation build-up); OpenCode uses `opencode serve` and its `generate` route.
- If the chosen provider fails, Marque falls back to the fastest provider that
  passed the last test. One that failed the test is skipped at once.
- When the request is unclear the AI asks back; answer by voice, no wake word needed.
- **Blocked**: `sudo`, `pkexec`, `su`, `pacman -S/-R`, `yay`, `mkfs`, `dd of=`,
  `rm -rf /` or `~`, writing to `/etc` `/usr` `/boot`, system `systemctl`,
  `curl | sh`, `~/.ssh`, `~/.gnupg`. **Confirm first**: `rm`, `mv`, `kill`,
  shutdown, `git push`, overwriting files, installing packages.
- Wake word: audio stays in memory; only speech segments go to Hex, locally,
  and only ones starting with a wake name become requests. Nothing else is logged.

## Requirements

Omarchy 4 · Hex 3.4+ (`hex labs on transcribe-files`,
the installer turns it on) · PipeWire (`pw-record`) · Python 3 (stdlib only) ·
at least one AI CLI or a local OpenAI-compatible server (ollama, llama.cpp,
LM Studio, `omarchy models`).

## Install

```bash
git clone https://github.com/andrecards/omarchy-marque.git ~/src/omarchy-marque
~/src/omarchy-marque/instalar.sh     # copies the plugin, adds Super+F11, starts the wake word
```

`omarchy-restart-shell` after updating `Service.qml` (services don't hot-reload).

## Settings — `~/.config/marque/config.json`

Open it from the panel (󰒓) or with `marque config`. Every key has a default.

| Key | What it does |
|-----|--------------|
| `nomes` | Wake names; default `Omarchy`, `Archy` |
| `ocultos` | Providers hidden from the panel and from fallback |
| `provedor` | AI provider: `claude`, `antigravity`, `codex`, `gemini`, `opencode`, `omp`, `pi`, `local` |
| `modelos` | Model per provider (`haiku` and `gemini-3.8-flash-low` by default, the fastest) |
| `local` | `url` and `modelo` of a local server; empty = auto-detect |
| `idioma` | Transcription language; empty = Omarchy's |
| `microfone` | PipeWire source name (`wpctl status`); empty = default |
| `tempo_limite_ia` | AI timeout in seconds |
| `instrucoes_extras` | Your own rules for the AI, free text |
| `barreira` | Extra regexes to `bloquear` (block) or `confirmar` (confirm) |

## CLI

`marque ouvir|parar|alternar` · `marque texto "<request>"` · `marque confirmar|cancelar` ·
`marque provedor [name]` · `marque provedores [testar]` · `marque modelo <provider> [model]` ·
`marque ocultar <provider>` · `marque nome [name]` · `marque voz [liga|desliga|alterna]` ·
`marque consumo [zerar]` · `marque config` · `marque status` ·
`marque openbot "<task>"` · `marque auditar [--ancora [n:hash]]` · `marque-remoto` (SSH, see below)

## OpenBot bridge and remote access

Optional; nothing here runs unless you set it up.

### `marque openbot "<task>"` — send a task to OpenBot

Posts the task to an OpenBot webhook, signed with HMAC-SHA256. Put the URL and
the signing secret in their own file, outside any repository and never in
`config.json` or on the command line:

```bash
install -m 600 /dev/null ~/.config/marque/openbot.env
$EDITOR ~/.config/marque/openbot.env       # two lines:
#   OPENBOT_WEBHOOK_URL=https://…
#   OPENBOT_WEBHOOK_SECRET=…
marque openbot "run the tests of project X"
```

It fails closed, and fixes nothing silently, if the file or its folder is a
symlink, the file isn't yours or has more than one hard link, has any
group/other permission (the message prints the exact `chmod 600 <file>`), the
folder is writable by others, or the file lives inside a git repository
(including one named by `GIT_DIR`/`GIT_WORK_TREE`). The URL must be `https://`
(plain `http://` only for 127.0.0.1), redirects are not followed, the request
times out after 10 s, and neither the URL nor the secret appears in logs or
error messages. Exit code: `0` sent · `1` failed (network, or HTTP
400/401/404/413/503, each explained) · `2` bad usage or credentials.

### `marque-remoto` — SSH entry with a forced command

Lets another machine (for example the OpenBot server) hand a request to this PC
over SSH, with nothing else. In `~/.ssh/authorized_keys` (Marque never touches
`~/.ssh`; you add this yourself):

```
restrict,from="203.0.113.10",command="/home/YOU/.local/bin/marque-remoto" ssh-ed25519 AAAA… openbot
```

Use a dedicated key, `restrict` (no forwarding, no pty, no `~/.ssh/rc`) and
`from=` with the address of the machine that connects. OpenSSH has no `no-env`
option (see `man sshd`; a key line with an unknown option can be rejected), so
the environment is handled in two other places: keep `PermitUserEnvironment no`
(the default) and don't widen `AcceptEnv` beyond `LANG LC_*` in `sshd_config`;
and `marque-remoto` itself runs under `python3 -I` (ignores `PYTHON*`), starts
the child with an allowlisted environment (`HOME USER LOGNAME LANG LC_*`, a fixed
`PATH`, and the validated session variables below) and never copies `LD_*`,
`PYTHON*`, `BASH_ENV`, `ENV`, `IFS`, `GIT_*` or anything else.
`XDG_RUNTIME_DIR` is used only if it is yours, mode `0700`, not a symlink, and
`DBUS_SESSION_BUS_ADDRESS` only if its socket is inside it; otherwise Marque
carries on without the on-PC toast.

It reads only `$SSH_ORIGINAL_COMMAND` and accepts exactly two forms; everything
else is refused (exit 2). The input never goes through a shell.

| Command | What it does |
|---------|--------------|
| `texto <request>` | Runs `marque texto` in remote mode and prints one line of JSON: `fase`, `mensagem`, `acoes`, `riscos`, `motivo` |
| `status` | Same JSON for the current state; changes nothing |

Requests are plain text, up to 500 characters and 1024 bytes, without control
characters or these shell characters: `` $ & ( ) * ; < > \ ` { | } ``. (`?` and
`!` are allowed: ordinary punctuation, harmless without a shell. A URL with
`&` is therefore refused.) There is no `confirmar`/`cancelar` here: risky
actions are confirmed by you on the PC (toast). `mensagem` is cut at 1000
characters; command output inside it is already limited to the last 300 by Marque.

Exit codes, the same for `marque texto` and `marque-remoto` (also in `--help`);
each is decided by the exit code of `marque texto`, never inferred from the state file:

| Exit | Meaning |
|------|---------|
| `0` | done |
| `1` | failed (AI error, a command failed, request not understood) |
| `2` | invalid usage / refused input (`marque-remoto` only: bad `SSH_ORIGINAL_COMMAND`) |
| `3` | waiting for you on the PC (confirmation, or a question) |
| `4` | blocked by the guard (any action rated *blocked*) |
| `5` | busy: another request is running; nothing was lost, try later |
| `6` | refused by remote mode (the PC is waiting for your answer, a recording is in progress, or the request tried to cancel), or `marque-remoto` timed out |

A plan the AI returns malformed (unknown action type, too many actions) is an
AI error, exit `1`, not a guard refusal.

**Remote mode** (`MARQUE_ORIGEM=remoto`, set only by `marque-remoto` for the
child process; it can only make Marque stricter) differs from voice in these ways:
any shell command the guard rates *medium* and any `abrir_url` (open a URL) is
treated as *high* and waits for your confirmation on the PC; a remote request
can't answer, confirm or cancel what is waiting on the PC; and every log record
carries `"origem": "remoto"` (`"voz"` otherwise; the record of a later
confirmation says `"pedido_origem": "remoto"`). `marque texto` exits `5` instead of
silently dropping the request when another one is running.

### `marque auditar` — tamper-evident history

Each record in `~/.local/state/marque/historico.jsonl` carries the SHA-256 of
the previous one (`anterior`) and its own (`hash`). `marque auditar` re-checks
the chain, read-only (it takes a shared lock, so it never reads a half-written
line), and prints JSON with the first broken line, if any (exit `1` when broken,
`2` if the file can't be read). Lines from before this feature are accepted as
legacy. The file is created `0600` (and tightened if it already existed) and each
record is `fsync`ed.

**Cutting off the end of the file is only detectable with an anchor.** Run
`marque auditar --ancora` to print one (`<n>:<hash>`), keep it **off this
machine**, and later check with `marque auditar --ancora <n>:<hash>`: it fails
if the history is shorter than `n` records or record `n` changed. Growing is
fine. The idea of a hash-chained log comes from `akitaonrails/ai-jail`; no code
was copied.

### Hardening notes

- `~/.local/state/marque` is created `0700` (and `instalar.sh` sets it), and the
  history and credential files are `0600`. If your shell's `umask` is looser
  than `077`, run `umask 077` in the session that creates your own files, such
  as `openbot.env`.

### Threat model — read this

- **The guard is a list of regexes. It prevents accidents; it is not a
  security boundary.** A determined or lucky request can get past a regex.
  The real boundaries here are: the SSH key with a forced command, the
  two accepted forms, no shell, a minimal child environment, and your own
  confirmation on the PC.
- Whoever holds the SSH key can ask the AI to plan things for your user
  account. **Low-risk actions run without confirmation, remote or not**:
  `abrir_app` only opens an application that is installed, by name, and `sistema`
  actions are Marque's own fixed commands (volume, brightness, lock, screenshot,
  close window); neither carries free-form content from the request. Opening a
  URL or running a shell command can, so in remote mode those need your
  confirmation. Treat the key like a password: dedicated key, `restrict`,
  `from=`, revoke it when unused.
- `status` and a finished request return the message the AI/command produced
  (cut at 1000 characters), which can include command output.
- The prompt goes to your AI provider, so text injected into a request can
  steer the plan; that is why risky steps need your confirmation.
- The chained log detects accidental or partial edits. Anyone who can write the
  file can rebuild the whole chain; only an anchor kept elsewhere reveals that.
- The webhook secret lives in a 0600 file; a process running as you can read it.
  OpenBot checks the timestamp (±300 s) and a unique delivery id, so keep the
  PC clock correct.

## Tests

```bash
python3 -B -m unittest discover -s tests
omarchy plugin validate ~/.config/omarchy/plugins/io.github.andrecards.marque
```

## License

MIT
