# Omarvox: assistente de voz do Omarchy

[English](README.md) · **Português (Brasil)**

Diga **“Omarchy, abra a calculadora”** (ou aperte **Super + F11** e fale) e o
Omarchy faz. Ele para de ouvir sozinho quando você para de falar. Comandos
simples rodam na hora, no seu computador; o resto vai para a IA que você
escolher (Claude Code, Antigravity, OpenCode, Codex, Gemini, Oh My Pi, Pi ou
modelo local). Todo comando de shell que a IA propõe espera a sua confirmação, com o
texto exato na tela.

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
            barreira: app / site / comando fixo → executa · qualquer comando de shell → você confirma o texto exato
                      · obviamente perigoso → recusa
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

## Segurança e modelo de ameaça

**Todo comando de shell é confirmado por você, com o texto exato.** O que a IA
devolver como ação `comando` ou `terminal` espera uma confirmação explícita e
confiável — clicar em *Confirmar* na tela (que envia `omarvox confirmar --hash <código>`
para o plano exato exibido) ou rodar `omarvox confirmar --hash <código>` no terminal —
e o aviso mostra o comando literal, não a descrição que a IA deu para ele. A entrada
por voz nunca autoriza execução de shell. Só isto roda sem perguntar: abrir um
aplicativo instalado pelo nome, abrir um endereço `http(s)` e os comandos fixos do
próprio Omarvox (volume, brilho, travar, print, fechar janela).

| O quê | O que acontece |
|-------|----------------|
| app, site `http(s)`, comando fixo do Omarvox | executa |
| qualquer comando de shell (`comando`/`terminal`) | **espera a sua confirmação**, sempre |
| obviamente perigoso (`sudo`, `rm -rf /`, `mkfs`, `curl \| sh`, `~/.ssh`, `omarvox confirmar`…) e as suas regras em `barreira.bloquear` | recusado |

- **A lista de regex não é uma fronteira de segurança.** Ela é um cinto: recusa o
  óbvio (`sudo`, `rm -rf ~`…) e dá um motivo legível. Um comando que ela não
  reconhece (`bash -c`, `python3 -c`, `find -delete`, `perl -e`…) *não* é tido como
  seguro: pede confirmação como todos os outros. A fronteira é você ler o comando.
- **O que você confirma é o que roda.** O plano pendente fica em
  `$XDG_RUNTIME_DIR/omarvox/pending.json` (modo `0600`, pasta `0700`, escrita
  atômica) com um SHA-256 do JSON canônico (chaves ordenadas, UTF-8) de **tudo o que
  decide a execução**: tipo, origem (`voz` ou `texto`), o que foi ouvido, a resposta
  mostrada, a hora de criação (`criado`), um nonce aleatório e a lista de ações. O
  `confirmar` abre o arquivo **uma vez**, com `O_NOFOLLOW`, confere o mesmo descritor
  (arquivo comum, seu, sem acesso para grupo/outros, sem hardlink) e lê o conteúdo
  dele. Recusa, sem executar nada, se isso falhar, se o hash não bater (então esticar o
  prazo editando `criado` é pego), se as ações não passarem mais pelo esquema de plano da
  IA, se o guard as bloquear agora, se o relógio estiver mais de 5 s antes de `criado`,
  ou se passaram **120 segundos**. Só então roda as ações relidas e verificadas. O hash
  fica no mesmo arquivo do plano, então pega acidente, edição parcial e troca entre
  mostrar e executar; quem já escreve dentro da sua pasta de runtime consegue
  reescrever os dois, mas essa pessoa é você.
- **Voz não confirma execução de shell.** A escuta contínua do microfone nunca
  aceita resposta sem palavra de ativação durante uma confirmação, e mesmo um “sim” de
  frase inteira (“sim”, “ok”, “pode”, “sim, pode”, “yes, go ahead”) nunca executa o
  plano pendente — ele continua aguardando o clique em *Confirmar* ou
  `omarvox confirmar --hash <código>`. Um “não” de frase inteira cancela; qualquer
  outra frase é assunto novo: **ela descarta o plano que esperava** e vira um pedido novo.
- **Comandos longos** (mais de 200 caracteres no total, com quebra de linha ou mais de
  8 ações) não cabem no aviso: ele mostra o início (cortado num ponto seguro), o tamanho
  e quantas linhas ficaram de fora, e o botão *Confirmar* fica desabilitado. A própria
  mensagem do aviso traz um código de 12 caracteres e o que digitar:
  `omarvox pendente` (imprime o texto inteiro) e depois `omarvox confirmar --hash
  <código>`. Caracteres que se escondem no texto (controle, bidi, largura zero, espaços
  incomuns, marcas de combinação) aparecem como `\u{hex}`; comando com caracteres não
  ASCII ganha um aviso, e o `omarvox pendente` os nomeia.
- **Códigos de saída do `omarvox confirmar`** (também no `--help`); ele pega o lock do
  pipeline, então não se sobrepõe a outro turno, e nunca falha em silêncio:

  | Saída | Significado |
  |-------|-------------|
  | `0` | executado |
  | `1` | a execução falhou |
  | `2` | uso inválido |
  | `3` | ainda aguarda: falta o código do `--hash` ou ele está curto demais |
  | `4` | bloqueado pelo guard agora |
  | `5` | ocupado: outro pedido em andamento |
  | `6` | recusado: expirado (mais de 2 minutos), adulterado ou `--hash` não confere |
  | `7` | nada aguardando confirmação |

- **Um turno por vez.** A voz, o `omarvox texto` e o `omarvox confirmar` pegam o mesmo
  lock do pipeline, então um “sim” falado não roda enquanto outro turno (ou um
  `confirmar`) segura o plano pendente: quem perde não executa nada, não mexe no plano
  nem no estado, e a gravação é apagada (o `confirmar` sai com `5`). Um arquivo de lock
  que não dá para usar (link simbólico, sem permissão) conta como ocupado e fica
  registrado no histórico. Se o próprio histórico não puder ser gravado, o turno
  continua e você recebe uma notificação por sessão (só o motivo, nunca o comando).
- Um comando que o próprio Omarvox roda recebe `OMARVOX_EXECUTANDO=1`, e
  `omarvox confirmar` e `omarvox texto` se recusam quando ela existe. O guard também
  bloqueia comandos que citam `omarvox` junto de `confirmar`/`texto`, interpretadores
  (`python3 -m omarvox`, `perl`/`ruby`/`node`/`lua`/`php` que o citem), o caminho real
  desta instalação, links ou cópias do entrypoint e edição dos arquivos de estado
  dele. **Limite**: isso é uma lista de padrões, então ofuscação (`x=omar''vox; $x
  confirmar`, globs, texto codificado) não é reconhecida, e outra automação do desktop
  poderia clicar em *Confirmar*. É só defesa em profundidade: o comando ainda precisa
  da sua confirmação antes.
- Abrir uma URL roda sem perguntar, então só entram endereços `http(s)` simples e com
  host: usuário/senha antes do host (`https://banco.com@evil.com`), barra invertida ou
  outro esquema são recusados. O aviso mostra o host (hosts não ASCII em punycode,
  `xn--…`) entre colchetes antes do endereço completo.
- Um provedor de IA errado ou comprometido ainda pode propor um comando danoso, e
  você ainda pode confirmar um que não leu direito. O Omarvox reduz isso a uma
  decisão tomada de propósito, diante do texto exato.
- O pedido vai para o provedor de IA que você escolheu. O histórico
  (`~/.local/state/omarvox/historico.jsonl`, modo `0600` numa pasta `0700`) guarda os
  planos e o SHA-256 dos confirmados.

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

O marketplace não roda o `instalar.sh`: instalar por ele só copia o plugin. O
atalho do Hyprland, os dois serviços de usuário, o link em `~/.local/bin` e a
configuração do Hex acima só existem se você rodar o `./instalar.sh`; sem eles o
plugin e o aviso funcionam, mas não há `Super + F11` nem nome de chamada até você
fazer esses passos à mão (leia o script, ele é curto). Para desfazer qualquer um à
mão: apague `~/.config/hypr/omarvox.lua` e as duas linhas do `hyprland.lua`;
`systemctl --user disable --now omarvox-motor omarvox-escuta` e apague os dois
arquivos de unidade em `~/.config/systemd/user/`; remova `~/.local/bin/omarvox`.
O `./desinstalar.sh` faz tudo isso de uma vez.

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
| `barreira` | Regex extras para `bloquear` ou `confirmar`; todo comando de shell já pede confirmação, então `confirmar` só muda o motivo mostrado |

Arquivos: histórico em `~/.local/state/omarvox/historico.jsonl`, consumo em
`~/.local/state/omarvox/consumo.json`.

## CLI

`omarvox ouvir|parar|alternar` · `omarvox texto "<pedido>"` · `omarvox confirmar [--hash <código>]|cancelar` ·
`omarvox pendente` ·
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
