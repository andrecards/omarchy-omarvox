# Omarvox: assistente de voz do Omarchy

[English](README.md) · **Português (Brasil)**

Diga **“Omarchy, abra a calculadora”** (ou aperte **Super + F11** e fale) e o
Omarchy faz. Ele para de ouvir sozinho quando você para de falar. Comandos
simples rodam na hora, no seu computador; o resto vai para a IA que você
escolher (Claude Code, Antigravity, OpenCode, Codex, Gemini, Oh My Pi, Pi ou
modelo local), atrás de uma barreira que bloqueia root e pede confirmação antes
do que for arriscado.

A interface segue o idioma do Omarchy (Setup › Region › Language): inglês por
padrão, com português do Brasil incluído. Cada idioma novo é um arquivo JSON.

## O que você vê

- **Ícone na barra** (󰗋): clique abre o painel; botão direito fala na hora.
- **Painel**: chave da palavra de chamada, botão grande *Falar agora*, todos os
  provedores de IA encontrados na máquina com o status de cada um (pronto +
  latência, *precisa de login*, *instalação quebrada*…), botão *Testar* que
  confere cada um de verdade, e histórico.
- **Medidor de tokens** (󰄨): tokens gastos por provedor e modelo, hoje ou no
  total (entrada, saída, cache, pedidos e custo em US$ quando o provedor
  informa, como o Claude), com botão Zerar. Também `omarvox consumo`.
- **Configurações** (engrenagem): nomes de chamada (padrão Omarchy; você adiciona os seus),
  mostrar ou esconder cada provedor e escolher o modelo de cada um numa lista,
  sem editar arquivo.
- **Aviso** no canto das notificações: uma linha curta (*Pensando com
  Claude…*, *São 14:05*). Clique para ver os detalhes e os botões
  *Confirmar / Cancelar / Responder*.

## Como usar

| Jeito | O que fazer |
|-------|-------------|
| Voz | Diga “Omarchy, …” ou o nome que você cadastrou (ou só o nome, espere “Pode falar…” e fale) |
| Atalho | Aperte **Super + F11** e fale; para sozinho no silêncio (apertar de novo termina na hora) |
| Barra | Clique no ícone 󰗋 para o painel; botão direito fala na hora |
| Terminal | `omarvox texto "abra o brave"` |

Comandos rápidos (sem IA), em português e inglês: abrir e fechar apps, abrir
site, pesquisar no Google ou YouTube, volume, brilho, fechar janela, tela cheia,
travar a tela, print, hora e data.

## Como funciona

```
nome "Omarchy, …" ──────┐
Super + F11 ────────────┼─> grava até você parar de falar ─> transcreve (Hex, local)
botão direito / Falar ──┘            │
                                 ▼
            caminho rápido (abrir/fechar apps, volume, brilho, travar, pesquisa, hora…)
                                 │ nada reconhecido
                                 ▼
            provedor de IA (sem ferramentas, somente leitura) ─> plano em JSON
                                 ▼
            barreira: seguro → executa · comando → executa e avisa · arriscado → confirma · bloqueado → recusa
```

- A IA **não executa nada**. Roda sem ferramentas ou somente leitura
  (`claude --tools ""`, `agy --mode plan --sandbox`, `codex --sandbox read-only`,
  `opencode --agent plan`, `omp/pi --no-tools`) e só devolve um plano em JSON.
  Nenhum provedor é aberto com `--yolo` ou com permissões liberadas (testado).
- **Motor quente** (`omarvox-motor.service`): o provedor escolhido fica
  carregado e esperando, então o pedido não paga a abertura da CLI.
- Se o provedor escolhido falhar, o Omarvox passa para o mais rápido que passou
  no último teste. Quem falhou no teste é pulado na hora.
- Quando o pedido não está claro, a IA pergunta; responda por voz, sem dizer o nome.
- Escuta do nome: o áudio fica na memória; só trechos de fala vão para o Hex,
  localmente, e só os que começam com um nome de chamada viram pedido. Nada
  mais é gravado em log.

## Segurança

| Nível | O que acontece | Exemplos |
|-------|----------------|----------|
| seguro | executa | abrir app, site http(s), comandos fixos do Omarvox |
| comando | executa e avisa | `ls`, `omarchy-theme-set` |
| pede confirmação | espera “sim” ou o clique | `rm`, `mv`, `kill`, desligar, `git push`, sobrescrever arquivo, instalar pacote |
| bloqueado | nunca roda | `sudo`, `pkexec`, `su`, `pacman -S/-R`, `yay`, `mkfs`, `dd of=`, `rm -rf /` ou `~`, escrever em `/etc` `/usr` `/boot`, `systemctl` do sistema, `curl \| sh`, `~/.ssh`, `~/.gnupg` e as suas regras |

## Velocidade

O tempo era quase todo a CLI da IA abrindo do zero a cada pedido. O motor
quente deixa o provedor escolhido já carregado. Medido de ponta a ponta:
Claude ~3,3 s → ~2,1 s; OpenCode ~6,9 s → ~2,4–4,6 s; Antigravity ~9,5 s → ~4,9 s.
Comandos simples (abrir/fechar app, volume, hora…) não usam IA: ~0,1 s.

## Provedores

O painel lista todos os encontrados e o botão **Testar** confere cada um de
verdade. Para os que aparecem como “Precisa de login”, abra a CLI no terminal
(`codex`, `omp`, `pi`) e entre na conta; depois clique em Testar.

## Requisitos

Omarchy 4 · Hex 3.4+ (`hex labs on transcribe-files`, o instalador liga) ·
PipeWire (`pw-record`) · Python 3 (só biblioteca padrão) · pelo menos uma CLI
de IA ou um servidor local compatível com OpenAI (ollama, llama.cpp,
LM Studio, `omarchy models`).

## Instalar / atualizar

```bash
git clone https://github.com/andrecards/omarchy-omarvox.git ~/src/omarchy-omarvox
~/src/omarchy-omarvox/instalar.sh   # copia o plugin, cria o Super+F11, liga a escuta do nome
omarchy-restart-shell              # só se mudou Service.qml (serviços não recarregam a quente)
```

### O que o instalador altera

Tudo é explícito e se desfaz com `./desinstalar.sh`:

- copia o plugin para `~/.config/omarchy/plugins/io.github.andrecards.omarvox/` e o ativa na barra;
- cria `~/.config/hypr/omarvox.lua` (o atalho `Super + F11`) e **acrescenta duas linhas** ao `~/.config/hypr/hyprland.lua` (um comentário e `require("hypr.omarvox")`); o resto do arquivo não é reescrito;
- instala dois serviços de usuário, `omarvox-motor` e `omarvox-escuta`, em `~/.config/systemd/user/`;
- cria o link `~/.local/bin/omarvox`;
- pede ao Hex para ligar o `transcribe-files` e põe "Omarvox" no vocabulário dele (o `hex` precisa estar instalado).

Nenhuma outra configuração é tocada. Suas opções ficam em `~/.config/omarvox/`.

## Desinstalar

```bash
~/src/omarchy-omarvox/desinstalar.sh                 # mantém suas opções e o histórico
~/src/omarchy-omarvox/desinstalar.sh --apagar-dados  # apaga também ~/.config/omarvox e ~/.local/state/omarvox
```

Para e remove os dois serviços, apaga `hypr/omarvox.lua` e as duas linhas que ele pôs no
`hyprland.lua`, o link `omarvox` e o plugin. A entrada "Omarvox" no vocabulário do Hex fica
(remova no app do Hex). Depois rode `omarchy-restart-shell`.

## Configuração: `~/.config/omarvox/config.json`

Abra pelo painel (󰒓) ou com `omarvox config`. Toda chave tem padrão.

| Chave | O que faz |
|-------|-----------|
| `nomes` | Nomes de chamada; padrão `Omarchy`; adicione os seus em Configurações ou com `omarvox nome <nome>` |
| `ocultos` | Provedores escondidos do painel e do plano B |
| `provedor` | Provedor de IA: `claude`, `antigravity`, `codex`, `gemini`, `opencode`, `omp`, `pi`, `local` |
| `modelos` | Modelo de cada provedor (`haiku` e `gemini-3.8-flash-low` por padrão, os mais rápidos) |
| `local` | `url` e `modelo` de um servidor local; vazio = detecta sozinho |
| `idioma` | Idioma da transcrição; vazio = o do Omarchy |
| `microfone` | Nome da fonte no PipeWire (`wpctl status`); vazio = padrão |
| `tempo_limite_ia` | Tempo máximo da IA, em segundos |
| `instrucoes_extras` | Suas regras para a IA, texto livre |
| `barreira` | Regex extras para `bloquear` ou `confirmar` |

Arquivos: histórico em `~/.local/state/omarvox/historico.jsonl`, consumo em
`~/.local/state/omarvox/consumo.json`.

## CLI

`omarvox ouvir|parar|alternar` · `omarvox texto "<pedido>"` · `omarvox confirmar|cancelar` ·
`omarvox provedor [nome]` · `omarvox provedores [testar]` · `omarvox modelo <provedor> [modelo]` ·
`omarvox ocultar <provedor>` · `omarvox nome [nome]` · `omarvox voz [liga|desliga|alterna]` ·
`omarvox consumo [zerar]` · `omarvox config` · `omarvox status`

## Testes

```bash
python3 -B -m unittest discover -s tests
omarchy plugin validate ~/.config/omarchy/plugins/io.github.andrecards.omarvox
```

## Licença

MIT
