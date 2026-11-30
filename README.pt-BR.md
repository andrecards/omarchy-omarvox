# Marque: assistente de voz do Omarchy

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
  informa, como o Claude), com botão Zerar. Também `marque consumo`.
- **Configurações** (engrenagem): nomes de chamada (Omarchy, Archy, Marque),
  mostrar ou esconder cada provedor e escolher o modelo de cada um numa lista,
  sem editar arquivo.
- **Aviso** no canto das notificações: uma linha curta (*Pensando com
  Claude…*, *São 14:05*). Clique para ver os detalhes e os botões
  *Confirmar / Cancelar / Responder*.

## Como usar

| Jeito | O que fazer |
|-------|-------------|
| Voz | Diga “Omarchy, …”, “Archy, …” ou “Marque, …” (ou só o nome, espere “Pode falar…” e fale) |
| Atalho | Aperte **Super + F11** e fale; para sozinho no silêncio (apertar de novo termina na hora) |
| Barra | Clique no ícone 󰗋 para o painel; botão direito fala na hora |
| Terminal | `marque texto "abra o brave"` |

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
- **Motor quente** (`marque-motor.service`): o provedor escolhido fica
  carregado e esperando, então o pedido não paga a abertura da CLI.
- Se o provedor escolhido falhar, o Marque passa para o mais rápido que passou
  no último teste. Quem falhou no teste é pulado na hora.
- Quando o pedido não está claro, a IA pergunta; responda por voz, sem dizer o nome.
- Escuta do nome: o áudio fica na memória; só trechos de fala vão para o Hex,
  localmente, e só os que começam com um nome de chamada viram pedido. Nada
  mais é gravado em log.

## Segurança

| Nível | O que acontece | Exemplos |
|-------|----------------|----------|
| seguro | executa | abrir app, site http(s), comandos fixos do Marque |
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
git clone https://github.com/andrecards/omarchy-marque.git ~/src/omarchy-marque
~/src/omarchy-marque/instalar.sh   # copia o plugin, cria o Super+F11, liga a escuta do nome
omarchy-restart-shell              # só se mudou Service.qml (serviços não recarregam a quente)
```

## Configuração: `~/.config/marque/config.json`

Abra pelo painel (󰒓) ou com `marque config`. Toda chave tem padrão.

| Chave | O que faz |
|-------|-----------|
| `nomes` | Nomes de chamada; padrão `Omarchy`, `Archy` |
| `ocultos` | Provedores escondidos do painel e do plano B |
| `provedor` | Provedor de IA: `claude`, `antigravity`, `codex`, `gemini`, `opencode`, `omp`, `pi`, `local` |
| `modelos` | Modelo de cada provedor (`haiku` e `gemini-3.8-flash-low` por padrão, os mais rápidos) |
| `local` | `url` e `modelo` de um servidor local; vazio = detecta sozinho |
| `idioma` | Idioma da transcrição; vazio = o do Omarchy |
| `microfone` | Nome da fonte no PipeWire (`wpctl status`); vazio = padrão |
| `tempo_limite_ia` | Tempo máximo da IA, em segundos |
| `instrucoes_extras` | Suas regras para a IA, texto livre |
| `barreira` | Regex extras para `bloquear` ou `confirmar` |

Arquivos: histórico em `~/.local/state/marque/historico.jsonl`, consumo em
`~/.local/state/marque/consumo.json`.

## CLI

`marque ouvir|parar|alternar` · `marque texto "<pedido>"` · `marque confirmar|cancelar` ·
`marque provedor [nome]` · `marque provedores [testar]` · `marque modelo <provedor> [modelo]` ·
`marque ocultar <provedor>` · `marque nome [nome]` · `marque voz [liga|desliga|alterna]` ·
`marque consumo [zerar]` · `marque config` · `marque status` ·
`marque openbot "<tarefa>"` · `marque auditar [--ancora [n:hash]]` · `marque-remoto` (SSH, veja abaixo)

## Ponte com o OpenBot e acesso remoto

Opcional; nada disto roda se você não configurar.

### `marque openbot "<tarefa>"`: manda uma tarefa ao OpenBot

Envia a tarefa a um webhook do OpenBot, assinada com HMAC-SHA256. A URL e o
segredo de assinatura ficam num arquivo próprio, fora de qualquer repositório,
nunca no `config.json` nem na linha de comando:

```bash
install -m 600 /dev/null ~/.config/marque/openbot.env
$EDITOR ~/.config/marque/openbot.env       # duas linhas:
#   OPENBOT_WEBHOOK_URL=https://…
#   OPENBOT_WEBHOOK_SECRET=…
marque openbot "rode os testes do projeto X"
```

Falha fechada, sem corrigir nada em silêncio, se o arquivo ou a pasta dele for
link simbólico, se o arquivo não for seu ou tiver mais de um link físico, se
tiver qualquer permissão de grupo/outros (a mensagem mostra o `chmod 600
<arquivo>` exato), se a pasta aceitar escrita de outros, ou se o arquivo estiver
dentro de um repositório git (inclusive um indicado por `GIT_DIR`/`GIT_WORK_TREE`).
A URL precisa ser `https://` (`http://` só para 127.0.0.1), redirecionamentos não
são seguidos, o envio tem timeout de 10 s, e nem a URL nem o segredo aparecem em
log ou mensagem de erro. Código de saída: `0` enviado · `1` falhou (rede, ou
HTTP 400/401/404/413/503, cada um explicado) · `2` uso ou credenciais inválidas.

### `marque-remoto`: entrada SSH com comando forçado

Deixa outra máquina (por exemplo o servidor do OpenBot) entregar um pedido a
este PC por SSH, e nada além disso. No `~/.ssh/authorized_keys` (o Marque nunca
mexe em `~/.ssh`; você mesmo adiciona):

```
restrict,from="203.0.113.10",command="/home/VOCE/.local/bin/marque-remoto" ssh-ed25519 AAAA… openbot
```

Use chave dedicada, `restrict` (sem encaminhamento, sem pty, sem `~/.ssh/rc`) e
`from=` com o endereço da máquina que conecta. O OpenSSH não tem a opção
`no-env` (veja `man sshd`; uma linha de chave com opção desconhecida pode ser
rejeitada), então o ambiente é tratado em outros dois lugares: mantenha
`PermitUserEnvironment no` (o padrão) e não alargue o `AcceptEnv` além de
`LANG LC_*` no `sshd_config`; e o próprio `marque-remoto` roda com `python3 -I`
(ignora `PYTHON*`), abre o filho com um ambiente de lista permitida (`HOME USER
LOGNAME LANG LC_*`, um `PATH` fixo e as variáveis de sessão validadas abaixo) e
nunca copia `LD_*`, `PYTHON*`, `BASH_ENV`, `ENV`, `IFS`, `GIT_*` nem o resto.
O `XDG_RUNTIME_DIR` só vale se for seu, modo `0700` e não for link, e o
`DBUS_SESSION_BUS_ADDRESS` só se o socket estiver dentro dele; senão o Marque
segue sem o aviso na tela do PC.

Ele lê só `$SSH_ORIGINAL_COMMAND` e aceita exatamente duas formas; o resto é
recusado (saída 2). A entrada nunca passa por shell.

| Comando | O que faz |
|---------|-----------|
| `texto <pedido>` | Roda `marque texto` em modo remoto e imprime uma linha de JSON: `fase`, `mensagem`, `acoes`, `riscos`, `motivo` |
| `status` | O mesmo JSON do estado atual; não altera nada |

O pedido é texto simples, até 500 caracteres e 1024 bytes, sem caracteres de
controle nem estes caracteres de shell: `` $ & ( ) * ; < > \ ` { | } ``. (`?` e
`!` passam: pontuação comum e inofensiva sem shell. Por isso uma URL com `&` é
recusada.) Não existe `confirmar`/`cancelar` aqui: o que é arriscado quem
confirma é você, no PC (aviso na tela). A `mensagem` é cortada em 1000
caracteres; a saída de comando dentro dela já vem limitada pelo Marque aos
últimos 300.

Códigos de saída, os mesmos de `marque texto` e `marque-remoto` (também no
`--help`); cada um é decidido pelo código de saída do `marque texto`, nunca
deduzido do arquivo de estado:

| Saída | Significado |
|-------|-------------|
| `0` | feito |
| `1` | falhou (erro da IA, um comando falhou, pedido não entendido) |
| `2` | uso inválido / entrada recusada (só no `marque-remoto`: `SSH_ORIGINAL_COMMAND` ruim) |
| `3` | esperando você no PC (confirmação ou pergunta) |
| `4` | bloqueado pelo guard (qualquer ação classificada como *bloqueado*) |
| `5` | ocupado: outro pedido em andamento; nada se perdeu, tente depois |
| `6` | recusado pelo modo remoto (o PC espera resposta sua, há gravação em andamento, ou o pedido tentou cancelar), ou o `marque-remoto` estourou o tempo |

Um plano malformado devolvido pela IA (tipo de ação desconhecido, ações demais) é
erro da IA, saída `1`, e não recusa do guard.

**Modo remoto** (`MARQUE_ORIGEM=remoto`, definido só pelo `marque-remoto` no
processo filho; ele só deixa o Marque mais rígido) difere da voz assim: todo
comando de shell que o guard classifica como *médio* e todo `abrir_url` (abrir
um endereço) viram *alto* e esperam a sua confirmação no PC; um pedido remoto
não responde, confirma nem cancela o que está esperando no PC; e todo registro do
histórico leva `"origem": "remoto"` (`"voz"` nos demais; o registro de uma
confirmação posterior traz `"pedido_origem": "remoto"`). `marque texto` sai com
`5` em vez de descartar o pedido em silêncio quando já há outro rodando.

### `marque auditar`: histórico à prova de adulteração casual

Cada registro de `~/.local/state/marque/historico.jsonl` leva o SHA-256 do
anterior (`anterior`) e o seu próprio (`hash`). `marque auditar` refaz a
cadeia, só leitura (com trava compartilhada: nunca lê uma linha pela metade), e
imprime JSON com a primeira linha quebrada, se houver (saída `1` se quebrada, `2`
se não leu o arquivo). Linhas de antes desta função valem como legado. O arquivo
é criado `0600` (e apertado se já existia) e cada registro recebe `fsync`.

**Cortar o fim do arquivo só é detectável com uma âncora.** Rode `marque auditar
--ancora` para imprimir uma (`<n>:<hash>`), guarde-a **fora desta máquina** e
confira depois com `marque auditar --ancora <n>:<hash>`: falha se o histórico
tiver menos de `n` registros ou se o registro `n` mudou. Crescer é normal. A ideia
de log encadeado por hash vem do `akitaonrails/ai-jail`; nenhum código foi copiado.

### Notas de endurecimento

- `~/.local/state/marque` é criada `0700` (o `instalar.sh` também ajusta), e o
  histórico e os arquivos de credencial ficam `0600`. Se o `umask` do seu shell
  for mais aberto que `077`, rode `umask 077` na sessão em que você cria os seus
  próprios arquivos, como o `openbot.env`.

### Modelo de ameaça: leia isto

- **O guard é uma lista de regex. Ele evita acidentes; não é uma fronteira de
  segurança.** Um pedido insistente ou com sorte pode passar por uma regex. As
  fronteiras de verdade aqui são: a chave SSH com comando forçado, as duas
  formas aceitas, a ausência de shell, o ambiente mínimo do filho e a sua
  confirmação no PC.
- Quem tem a chave SSH pode pedir à IA que planeje coisas na sua conta de
  usuário. **Ações de risco baixo rodam sem confirmação, remoto ou não**:
  `abrir_app` só abre um aplicativo instalado, pelo nome, e as ações `sistema`
  são comandos fixos do próprio Marque (volume, brilho, travar, print, fechar
  janela); nenhuma leva conteúdo livre do pedido. Abrir uma URL ou rodar um
  comando de shell leva, por isso no modo remoto essas pedem a sua confirmação.
  Trate a chave como senha: chave dedicada, `restrict`, `from=`, revogue quando
  não usar.
- `status` e um pedido concluído devolvem a mensagem que a IA/comando produziu
  (cortada em 1000 caracteres), que pode incluir saída de comando.
- O pedido vai para o seu provedor de IA; texto injetado num pedido pode
  influenciar o plano, e por isso o que é arriscado precisa da sua confirmação.
- O log encadeado detecta edição acidental ou parcial. Quem escreve no arquivo
  consegue refazer a cadeia toda; só uma âncora guardada em outro lugar revela isso.
- O segredo do webhook fica num arquivo 0600; um processo seu consegue lê-lo. O
  OpenBot confere o horário (±300 s) e um id de entrega único; mantenha o relógio
  do PC certo.

## Testes

```bash
python3 -B -m unittest discover -s tests
omarchy plugin validate ~/.config/omarchy/plugins/io.github.andrecards.marque
```

## Licença

MIT
