# Omarvox — voice assistant for Omarchy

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
            guard: safe → run · command → run + notify · risky → confirm · blocked → refuse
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

## Uninstall

```bash
~/src/omarchy-omarvox/desinstalar.sh                 # keeps your settings and history
~/src/omarchy-omarvox/desinstalar.sh --apagar-dados  # also deletes ~/.config/omarvox and ~/.local/state/omarvox
```

It stops and removes the two services, deletes `hypr/omarvox.lua` and the two lines it added to
`hyprland.lua`, the `omarvox` link and the plugin. The "Omarvox" entry in Hex's vocabulary stays
(remove it in the Hex app). Then run `omarchy-restart-shell`.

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
| `barreira` | Extra regexes to `bloquear` (block) or `confirmar` (confirm) |

## CLI

`omarvox ouvir|parar|alternar` · `omarvox texto "<request>"` · `omarvox confirmar|cancelar` ·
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
