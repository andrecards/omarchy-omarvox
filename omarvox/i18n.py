"""User-facing messages, in English with translations.

The language follows Omarchy's (~/.config/omarchy/language, set under
Setup > Region > Language), like the QML side. A missing language falls back
to its base (pt-BR -> pt) and then to English.
"""

import os
from pathlib import Path

CATALOG = {
    "en": {
        # pipeline
        "not_understood": "I didn't understand the request",
        "cancelled": "Cancelled",
        "thinking_with": "Thinking with {provider}…",
        "provider_switch": "{failed} failed; trying {other}…",
        "failed": "Failed: {details}",
        "blocked": "Blocked: {details}",
        "nothing_to_do": "Nothing to do",
        "confirm_q": "Confirm?",
        "running": "Running…",
        "done": "Done",
        "listening": "Listening…",
        "answer_now": "Go ahead, answer…",
        "speak_now": "Go ahead…",
        "transcribing": "Transcribing…",
        "record_failed": "Couldn't record: {error}",
        "notify_tested": "Omarvox: providers tested",
        "no_providers": "No AI provider found",
        # audio
        "too_short": "Recording too short; hold the shortcut while you speak",
        "heard_nothing": "I didn't hear anything; speak closer to the microphone",
        "hex_closed": "Hex isn't running; run `hex start`",
        "hex_silent": "Hex didn't respond",
        "hex_enable": "Turn on file transcription: hex labs on transcribe-files",
        "empty_recording": "The recording came out empty",
        # agent
        "err_login": "{name}: not signed in (open `{binary}` in a terminal and sign in)",
        "err_broken": "{name}: broken install (`{binary}` doesn't run)",
        "err_limit": "{name}: usage limit reached",
        "err_failed": "{name} failed: {details}",
        "err_timeout": "{name} took longer than {seconds}s",
        "err_missing": "{name} isn't installed",
        "err_no_json": "the AI didn't return a plan",
        "err_bad_plan": "the AI returned an invalid plan ({details})",
        "err_no_local": "no local model running (ollama, llama.cpp, LM Studio or omarchy models)",
        "err_local": "local model failed: {details}",
        # executor
        "exec_no_app": "couldn't find the app “{app}”",
        "exec_timeout": "took longer than {seconds}s",
        "exec_code": "exited with code {code}",
        "open_x": "Open {target}",
        "press_enter": "Omarvox: press Enter to close ",
        # fast path
        "volume_at": "Volume at {value}%",
        "volume_up": "Volume up",
        "volume_down": "Volume down",
        "mute": "Sound toggled",
        "brightness_at": "Brightness at {value}%",
        "brightness_up": "Brightness up",
        "brightness_down": "Brightness down",
        "close_window": "Window closed",
        "fullscreen": "Fullscreen toggled",
        "lock": "Screen locked",
        "screenshot": "Screenshot",
        "time_now": "It's {time}",
        "date_today": "Today is {date}",
        "searching": "Searching “{query}”",
        "opening": "Opening {name}",
        "closing": "Closing {name}",
        # guard reasons
        "g_root": "needs root",
        "g_disk": "writes to the disk directly",
        "g_forkbomb": "fork bomb",
        "g_packages": "installs or removes system packages",
        "g_wipe_home": "deletes the root or home folder",
        "g_perms_bulk": "changes permissions in bulk",
        "g_curl_sh": "runs a script downloaded from the internet",
        "g_system_service": "changes a system service",
        "g_secrets": "touches secrets",
        "g_system_dir": "writes to a system folder",
        "g_reset": "reinstalls or resets the system",
        "g_lock": "touches the lock screen",
        "g_delete": "deletes or moves files",
        "g_power": "shuts down or restarts",
        "g_kill": "ends processes",
        "g_git": "changes a git repository",
        "g_overwrite": "overwrites a file",
        "g_edit": "changes files or permissions",
        "g_user_service": "stops a user service",
        "g_omarchy": "changes Omarchy",
        "g_install": "installs or removes programs",
        "g_config": "touches system configuration",
        "g_user_block": "your block rule",
        "g_user_confirm": "your confirmation rule",
        "g_command": "runs a command",
        "g_free_shell": "free-form shell command: confirm the exact text",
        "g_self_confirm": "tries to drive Omarvox itself (confirm, send requests, edit its files)",
        "confirm_expired": "That confirmation expired (over 2 minutes); ask again",
        "confirm_tampered": "Refused: the saved plan doesn't match what was shown; nothing was run",
        "confirm_blocked": "Refused: the plan is blocked now ({details}); nothing was run",
        "confirm_long": "Long command ({size} characters): read it with `omarvox pendente`, then confirm with `omarvox confirmar --hash {code}`",
        "confirm_many": "Plan has {count} actions (only {shown} fit on screen): read all with `omarvox pendente`, then confirm with `omarvox confirmar --hash {code}`",
        "confirm_nothing": "Nothing is waiting for confirmation",
        "confirm_busy": "Busy: another request is running (or the lock file is unusable, see the history); try again in a moment",
        "log_failed_title": "Omarvox: history not saved",
        "log_failed": "Couldn't write historico.jsonl ({reason}). The request goes on; check that it is a normal file of yours.",
        "confirm_no_nested": "A command run by Omarvox can't confirm or send requests to Omarvox",
        "confirm_need_hash": "Confirmation requires the exact plan code: click Confirm on screen or run `omarvox confirmar --hash {code}`",
        "confirm_mismatch": "Refused: the confirmed code doesn't match the current pending plan; nothing was run",
        "confirm_trusted_required": "Voice cannot confirm shell execution. Click Confirm on screen or run `omarvox confirmar --hash {code}`",
        "g_fixed": "fixed Omarvox command",
        "g_app": "opens an app",
        "g_site": "opens a website",
        "g_bad_url": "address that isn't http(s)",
        "g_unknown": "unknown action type",
        "local_model": "Local model",
    },
    "pt": {
        "not_understood": "Não entendi o pedido",
        "cancelled": "Cancelado",
        "thinking_with": "Pensando com {provider}…",
        "provider_switch": "{failed} falhou; tentando {other}…",
        "failed": "Falhou: {details}",
        "blocked": "Bloqueado: {details}",
        "nothing_to_do": "Nada a fazer",
        "confirm_q": "Confirma?",
        "running": "Executando…",
        "done": "Feito",
        "listening": "Ouvindo…",
        "answer_now": "Pode responder…",
        "speak_now": "Pode falar…",
        "transcribing": "Transcrevendo…",
        "record_failed": "Não consegui gravar: {error}",
        "notify_tested": "Omarvox: provedores testados",
        "no_providers": "Nenhum provedor de IA encontrado",
        "too_short": "Gravação curta demais; segure o atalho enquanto fala",
        "heard_nothing": "Não ouvi nada; fale mais perto do microfone",
        "hex_closed": "O Hex não está aberto; rode `hex start`",
        "hex_silent": "O Hex não respondeu",
        "hex_enable": "Ligue a transcrição de arquivos: hex labs on transcribe-files",
        "empty_recording": "A gravação ficou vazia",
        "err_login": "{name}: sem login (abra `{binary}` no terminal e entre na conta)",
        "err_broken": "{name}: instalação quebrada (`{binary}` não roda)",
        "err_limit": "{name}: limite de uso atingido",
        "err_failed": "{name} falhou: {details}",
        "err_timeout": "{name} demorou mais de {seconds}s",
        "err_missing": "{name} não está instalado",
        "err_no_json": "a IA não devolveu um plano",
        "err_bad_plan": "a IA devolveu um plano inválido ({details})",
        "err_no_local": "nenhum modelo local rodando (ollama, llama.cpp, LM Studio ou omarchy models)",
        "err_local": "o modelo local falhou: {details}",
        "exec_no_app": "não achei o app “{app}”",
        "exec_timeout": "passou de {seconds}s",
        "exec_code": "saiu com código {code}",
        "open_x": "Abrir {target}",
        "press_enter": "Omarvox: Enter para fechar ",
        "volume_at": "Volume em {value}%",
        "volume_up": "Volume aumentado",
        "volume_down": "Volume abaixado",
        "mute": "Som alternado",
        "brightness_at": "Brilho em {value}%",
        "brightness_up": "Brilho aumentado",
        "brightness_down": "Brilho reduzido",
        "close_window": "Janela fechada",
        "fullscreen": "Tela cheia alternada",
        "lock": "Tela travada",
        "screenshot": "Captura de tela",
        "time_now": "Agora são {time}",
        "date_today": "Hoje é {date}",
        "searching": "Pesquisando “{query}”",
        "opening": "Abrindo {name}",
        "closing": "Fechando {name}",
        "g_root": "precisa de root",
        "g_disk": "mexe direto no disco",
        "g_forkbomb": "fork bomb",
        "g_packages": "instala ou remove pacotes do sistema",
        "g_wipe_home": "apaga a raiz ou a pasta pessoal",
        "g_perms_bulk": "altera permissões em massa",
        "g_curl_sh": "roda script baixado da internet",
        "g_system_service": "altera serviço do sistema",
        "g_secrets": "toca em segredos",
        "g_system_dir": "escreve em pasta do sistema",
        "g_reset": "reinstala ou reseta o sistema",
        "g_lock": "mexe na tela de bloqueio",
        "g_delete": "apaga ou move arquivos",
        "g_power": "desliga ou reinicia",
        "g_kill": "encerra processos",
        "g_git": "altera repositório git",
        "g_overwrite": "sobrescreve arquivo",
        "g_edit": "altera arquivos ou permissões",
        "g_user_service": "para serviço do usuário",
        "g_omarchy": "muda o Omarchy",
        "g_install": "instala ou remove programas",
        "g_config": "mexe na configuração do sistema",
        "g_user_block": "regra sua de bloqueio",
        "g_user_confirm": "regra sua de confirmação",
        "g_command": "roda um comando",
        "g_free_shell": "comando de shell livre: confirme o texto exato",
        "g_self_confirm": "tenta dirigir o próprio Omarvox (confirmar, mandar pedidos, mexer nos arquivos dele)",
        "confirm_expired": "Essa confirmação expirou (mais de 2 minutos); peça de novo",
        "confirm_tampered": "Recusado: o plano salvo não bate com o que foi mostrado; nada foi executado",
        "confirm_blocked": "Recusado: o plano está bloqueado agora ({details}); nada foi executado",
        "confirm_long": "Comando longo ({size} caracteres): leia com `omarvox pendente` e confirme com `omarvox confirmar --hash {code}`",
        "confirm_many": "Plano com {count} ações (só {shown} cabem no aviso): leia tudo com `omarvox pendente` e confirme com `omarvox confirmar --hash {code}`",
        "confirm_nothing": "Nada aguardando confirmação",
        "confirm_busy": "Ocupado: outro pedido está em andamento (ou o arquivo de lock está inutilizável, veja o histórico); tente de novo em instantes",
        "log_failed_title": "Omarvox: histórico não salvo",
        "log_failed": "Não consegui gravar o historico.jsonl ({reason}). O pedido continua; confira se é um arquivo comum seu.",
        "confirm_no_nested": "Um comando rodado pelo Omarvox não pode confirmar nem mandar pedidos ao Omarvox",
        "confirm_need_hash": "A confirmação exige o código exato do plano: clique em Confirmar na tela ou rode `omarvox confirmar --hash {code}`",
        "confirm_mismatch": "Recusado: o código confirmado não bate com o plano pendente atual; nada foi executado",
        "confirm_trusted_required": "Voz não pode confirmar execução de shell. Clique em Confirmar na tela ou rode `omarvox confirmar --hash {code}`",
        "g_fixed": "comando fixo do Omarvox",
        "g_app": "abre um aplicativo",
        "g_site": "abre um site",
        "g_bad_url": "endereço que não é http(s)",
        "g_unknown": "tipo de ação desconhecido",
        "local_model": "Modelo local",
    },
}

# Names the AI is told to answer in.
LANGUAGE_NAMES = {"en": "English", "pt": "Brazilian Portuguese (pt-BR)", "es": "Spanish",
                  "fr": "French", "de": "German", "it": "Italian"}


def language():
    """Omarchy's language code, e.g. "pt-BR" (OMARVOX_LANGUAGE overrides, for tests)."""
    code = os.environ.get("OMARVOX_LANGUAGE", "")
    if not code:
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        try:
            code = (config_home / "omarchy" / "language").read_text().strip()
        except OSError:
            code = ""
    return code or "en"


def _catalogs():
    code = language()
    base = code.split("-")[0].split("_")[0].lower()
    return [CATALOG[c] for c in (code, base) if c in CATALOG] + [CATALOG["en"]]


def t(key, **values):
    for catalog in _catalogs():
        if key in catalog:
            return catalog[key].format(**values) if values else catalog[key]
    return key


def ai_language():
    base = language().split("-")[0].lower()
    return LANGUAGE_NAMES.get(base, "the same language as the user's request")
