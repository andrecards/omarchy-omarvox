# Omarvox — voice assistant for Omarchy

**English** · [Português (Brasil)](README.pt-BR.md)

Say **“Omarchy, open the calculator”** (or press **Super + F11** and speak) and
Omarchy does it. It stops listening by itself when you stop talking. Simple commands run instantly on your machine; anything else
goes to the AI provider you pick — Claude Code, Antigravity, OpenCode, Codex,
Gemini, Oh My Pi, Pi or a local model. Every shell command the AI proposes waits
for your confirmation, with its exact text on screen.

The interface follows Omarchy's language (Setup › Region › Language): English
by default, Brazilian Portuguese included, more languages are one JSON file each.

## What you see

- **Bar icon** (󰗋): click for the panel, right-click to talk right away.
- **Panel**: wake-word switch, a big *Talk now* button, every AI provider found
  on the machine with its status (ready + latency, *sign in needed*, *broken
  install*…), a *Test* button that checks them for real, and history.
- **Token meter** (󰄨): tokens spent per provider and model, today or in total
  (input, output, cache, requests, and cost in US$ when the provider reports it,
  as Claude does), with a reset button. Also `omarvox consumo`.
- **Settings page** (gear): wake names (default Omarchy; add your own), show or hide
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
            guard: app / site / fixed command → run · any shell command → you confirm the exact text
                   · obviously dangerous → refuse
```

- The AI **never executes anything**. It runs with tools disabled or read-only
  (`claude --tools ""`, `agy --mode plan --sandbox`, `codex --sandbox read-only`,
  `opencode --agent plan`, `omp/pi --no-tools`) and only returns a JSON plan.
  No provider is ever started with `--yolo` or bypassed permissions (tested).
- **Warm engine** (`omarvox-motor.service`): the chosen provider is kept loaded
  and waiting, so a request skips the CLI start-up. Measured end to end:
  Claude ~3.3 s → ~2.1 s, OpenCode ~6.9 s → ~2.4–4.6 s, Antigravity ~9.5 s → ~4.9 s.
  Claude and Antigravity keep one fresh pre-opened process per request (no
  conversation build-up); OpenCode uses `opencode serve` and its `generate` route.
- If the chosen provider fails, Omarvox falls back to the fastest provider that
  passed the last test. One that failed the test is skipped at once.
- When the request is unclear the AI asks back; answer by voice, no wake word needed.
- **Refused outright**: `sudo`, `pkexec`, `su`, `pacman -S/-R`, `yay`, `mkfs`,
  `dd of=`, `rm -rf /` or `~`, writing to `/etc` `/usr` `/boot`, system `systemctl`,
  `curl | sh`, `~/.ssh`, `~/.gnupg`. **Everything else that is a shell command
  asks you first** (see *Security and threat model*).
- Wake word: audio stays in memory; only speech segments go to Hex, locally,
  and only ones starting with a wake name become requests. Nothing else is logged.

## Requirements

Omarchy 4 · Hex 3.4+ (`hex labs on transcribe-files`,
the installer turns it on) · PipeWire (`pw-record`) · Python 3 (stdlib only) ·
at least one AI CLI or a local OpenAI-compatible server (ollama, llama.cpp,
LM Studio, `omarchy models`).

## Install

```bash
git clone https://github.com/andrecards/omarchy-omarvox.git ~/src/omarchy-omarvox
~/src/omarchy-omarvox/instalar.sh     # copies the plugin, adds Super+F11, starts the wake word
```

`omarchy-restart-shell` after updating `Service.qml` (services don't hot-reload).

### What the installer changes

Everything is explicit and reversible with `./desinstalar.sh`:

- copies the plugin to `~/.config/omarchy/plugins/io.github.andrecards.omarvox/` and enables it on the bar;
- adds `~/.config/hypr/omarvox.lua` (the `Super + F11` shortcut) and **appends two lines** to `~/.config/hypr/hyprland.lua` (a comment and `require("hypr.omarvox")`); it never rewrites the rest of the file;
- installs two user services, `omarvox-motor` and `omarvox-escuta`, in `~/.config/systemd/user/`;
- links `~/.local/bin/omarvox`;
- asks Hex to enable `transcribe-files` and adds "Omarvox" to its vocabulary (`hex` must be installed).

It does not touch any other config. Your settings live in `~/.config/omarvox/`.

The marketplace does not run `instalar.sh`: installing from it only copies the
plugin. The Hyprland shortcut, the two user services, the `~/.local/bin` link and
the Hex setup above exist only if you run `./instalar.sh`; without them the plugin
and the toast work, but there is no `Super + F11` and no wake word until you do
those steps by hand (read the script, it is short). To undo any of them by hand:
delete `~/.config/hypr/omarvox.lua` and the two lines in `hyprland.lua`;
`systemctl --user disable --now omarvox-motor omarvox-escuta` and delete both unit
files in `~/.config/systemd/user/`; remove `~/.local/bin/omarvox`. `./desinstalar.sh`
does all of this at once.

## Uninstall

```bash
~/src/omarchy-omarvox/desinstalar.sh                 # keeps your settings and history
~/src/omarchy-omarvox/desinstalar.sh --apagar-dados  # also deletes ~/.config/omarvox and ~/.local/state/omarvox
```

It stops and removes the two services, deletes `hypr/omarvox.lua` and the two lines it added to
`hyprland.lua`, the `omarvox` link and the plugin. The "Omarvox" entry in Hex's vocabulary stays
(remove it in the Hex app). Then run `omarchy-restart-shell`.

## Security and threat model

**Every shell command is confirmed by you, with its exact text.** Whatever the AI
returns as a `comando` or `terminal` action waits for an explicit trusted
confirmation — clicking *Confirm* on screen (which sends `omarvox confirmar --hash <code>`
for the exact displayed plan) or running `omarvox confirmar --hash <code>` in a
terminal — and the toast shows the literal command, not the AI's description of
it. Voice input never authorizes shell execution. Only these run without asking:
opening an installed app by name, opening an `http(s)` address, and Omarvox's own
fixed commands (volume, brightness, lock, screenshot, close window).

| What | What happens |
|------|--------------|
| app, `http(s)` site, fixed Omarvox command | runs |
| any shell command (`comando`/`terminal`) | **waits for your confirmation**, always |
| obviously dangerous (`sudo`, `rm -rf /`, `mkfs`, `curl \| sh`, `~/.ssh`, `omarvox confirmar`…) and your own `barreira.bloquear` rules | refused |

- **The regex list is not a security boundary.** It is a seatbelt: it refuses the
  obvious (`sudo`, `rm -rf ~`…) and gives a readable reason. A command it doesn't
  recognise (`bash -c`, `python3 -c`, `find -delete`, `perl -e`…) is *not* assumed
  safe: it asks for confirmation like everything else. The boundary is you reading
  the command.
- **What you confirm is what runs.** The pending plan is saved in
  `$XDG_RUNTIME_DIR/omarvox/pending.json` (mode `0600`, folder `0700`, atomic write)
  with a SHA-256 of the canonical JSON (sorted keys, UTF-8) of **everything that
  decides the run**: kind, origin (`voz` or `texto`), what was heard, the answer shown,
  the creation time (`criado`), a random nonce and the list of actions. `confirmar`
  opens the file **once**, with `O_NOFOLLOW`, checks that same descriptor (regular
  file, yours, no group/other access, no hard link) and reads the content from it. It
  refuses, running nothing, if that fails, if the hash doesn't match (so stretching the
  timeout by editing `criado` is caught), if the actions no longer pass the AI plan
  schema, if the guard now blocks them, if the clock reads more than 5 s before
  `criado`, or if **120 seconds** passed. It then runs the re-read, verified actions.
  The hash sits in the same file as the plan, so it catches accidents, partial edits and
  a swap between showing and running; someone who can already write inside your runtime
  folder can rewrite both, but that someone is you.
- **Voice cannot confirm shell execution.** Continuous microphone listening never
  accepts wake-word-free replies during a confirmation, and even a whole-phrase "yes"
  ("yes", "sim", "ok", "yes, go ahead", "pode") never runs the pending plan — it keeps
  waiting for a click on *Confirm* or `omarvox confirmar --hash <code>`. Saying a
  whole-phrase "no" cancels; any other phrase is a new topic: **it discards the plan
  that was waiting** and is handled as a new request.
- **Long commands** (over 200 characters in total, with a line break, or more than 8
  actions) don't fit the toast: it shows the start (cut at a safe point), the size and
  how many lines are left out, and the *Confirm* button is disabled. The toast message
  itself carries a 12-character code and what to type: `omarvox pendente` (prints the
  full text) and then `omarvox confirmar --hash <code>`. Characters that hide in text
  (control, bidi, zero-width, unusual spaces, combining marks) are shown as `\u{hex}`;
  a command with non-ASCII characters gets a warning, and `omarvox pendente` names them.
- **Exit codes of `omarvox confirmar`** (also in `--help`); it takes the pipeline lock,
  so it can't overlap another turn, and it never fails silently:

  | Exit | Meaning |
  |------|---------|
  | `0` | executed |
  | `1` | the execution failed |
  | `2` | invalid usage |
  | `3` | still waiting: missing or short `--hash` code |
  | `4` | blocked by the guard now |
  | `5` | busy: another request is running |
  | `6` | refused: expired (over 2 minutes), tampered, or `--hash` mismatch |
  | `7` | nothing is waiting for confirmation |

- **One turn at a time.** Voice, `omarvox texto` and `omarvox confirmar` all take the
  same pipeline lock, so a spoken "yes" can't run while another turn (or a `confirmar`)
  holds the pending plan: the loser runs nothing, leaves the plan and the state alone,
  and its recording is deleted (`confirmar` exits `5`). A lock file that can't be used
  (symlink, no permission) counts as busy and is noted in the history. If the history
  itself can't be written, the turn goes on and you get one notification per session
  (reason only, never the command).
- A command Omarvox itself runs gets `OMARVOX_EXECUTANDO=1`, and `omarvox confirmar`
  and `omarvox texto` refuse to run when it is set. The guard also blocks commands that
  name `omarvox` together with `confirmar`/`texto`, interpreters (`python3 -m omarvox`,
  `perl`/`ruby`/`node`/`lua`/`php` mentioning it), the real path of this install, links
  or copies of its entrypoint, and edits to its state files. **Limit**: that is a list of
  patterns, so obfuscation (`x=omar''vox; $x confirmar`, globs, encoded strings) isn't
  recognised, and other desktop automation could click *Confirm*. It is defense in depth
  only: the command still needs your confirmation first.
- Opening a URL runs without asking, so only plain `http(s)` addresses with a host are
  accepted: a user/password before the host (`https://bank.com@evil.com`), a backslash
  or any other scheme is refused. The toast shows the host (non-ASCII hosts as
  punycode, `xn--…`) in brackets before the full address.
- A compromised or mistaken AI provider can still propose a harmful command, and
  you can still confirm one you didn't read carefully. Omarvox reduces that to a
  decision you take on purpose, in front of the exact text.
- The prompt and your request go to the AI provider you chose. History
  (`~/.local/state/omarvox/historico.jsonl`, mode `0600` in a `0700` folder) records
  plans and the SHA-256 of confirmed ones.

## Settings — `~/.config/omarvox/config.json`

Open it from the panel (󰒓) or with `omarvox config`. Every key has a default.

| Key | What it does |
|-----|--------------|
| `nomes` | Wake names; default `Omarchy`; add your own in Settings or with `omarvox nome <name>` |
| `ocultos` | Providers hidden from the panel and from fallback |
| `provedor` | AI provider: `claude`, `antigravity`, `codex`, `gemini`, `opencode`, `omp`, `pi`, `local` |
| `modelos` | Model per provider (`haiku` and `gemini-3.8-flash-low` by default, the fastest) |
| `local` | `url` and `modelo` of a local server; empty = auto-detect |
| `idioma` | Transcription language; empty = Omarchy's |
| `microfone` | PipeWire source name (`wpctl status`); empty = default |
| `tempo_limite_ia` | AI timeout in seconds |
| `instrucoes_extras` | Your own rules for the AI, free text |
| `barreira` | Extra regexes to `bloquear` (block) or `confirmar` (confirm); every shell command already asks, so `confirmar` only changes the stated reason |

## CLI

`omarvox ouvir|parar|alternar` · `omarvox texto "<request>"` · `omarvox confirmar [--hash <code>]|cancelar` ·
`omarvox pendente` ·
`omarvox provedor [name]` · `omarvox provedores [testar]` · `omarvox modelo <provider> [model]` ·
`omarvox ocultar <provider>` · `omarvox nome [name]` · `omarvox voz [liga|desliga|alterna]` ·
`omarvox consumo [zerar]` · `omarvox config` · `omarvox status`

## Tests

```bash
python3 -B -m unittest discover -s tests
omarchy plugin validate ~/.config/omarchy/plugins/io.github.andrecards.omarvox
```

## License

MIT
