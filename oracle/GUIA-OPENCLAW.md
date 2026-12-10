# OpenClaw 24 horas na Oracle Cloud (grátis)

Este guia coloca o **OpenClaw** (assistente pessoal de IA de código aberto)
rodando sozinho numa máquina gratuita da Oracle, conversando com você pelo
**Telegram** (ou WhatsApp).

O OpenClaw não roda a IA na máquina: ele chama uma IA pela internet
(Gemini, Claude, OpenAI etc.). A máquina só precisa ficar ligada.

---

## Parte 1 — Criar a máquina na Oracle (você faz no site)

Siga as Etapas 1, 2 e 4 do seu PDF "Guia Oracle Cloud n8n Agente":

1. Criar a conta Free Tier (cartão de crédito físico, dados iguais aos do cartão).
2. Criar a instância **VM.Standard.A1.Flex** com **Ubuntu 24.04**, com o selo
   **Always Free-eligible**. Salve o arquivo `.key` da chave SSH.
3. Anotar o **IP público** da máquina.

> **Pode pular a Etapa 3 do PDF (abrir portas 80 e 443).** O OpenClaw não
> precisa de nenhuma porta aberta. Quanto menos portas abertas, mais seguro.

Se aparecer **"Out of capacity"**, troque o Availability Domain (AD-1, AD-2,
AD-3) e tente de novo — às vezes leva alguns dias.

---

## Parte 2 — Entrar na máquina

No terminal do seu computador, na pasta onde está a chave:

```bash
chmod 400 sua-chave.key          # no Windows, pule esta linha
ssh -i sua-chave.key ubuntu@SEU_IP_PUBLICO
```

---

## Parte 3 — Instalar o OpenClaw

Já dentro da máquina, rode:

```bash
curl -fsSL https://raw.githubusercontent.com/corporativogeovane-bot/postinsta/claude/optimistic-hamilton-kron4h/oracle/preparar-servidor.sh -o preparar-servidor.sh
bash preparar-servidor.sh
```

> Se o repositório for privado esse link não funciona. Nesse caso, copie o
> conteúdo do arquivo `oracle/preparar-servidor.sh`, crie o arquivo na
> máquina com `nano preparar-servidor.sh`, cole, salve (Ctrl+O, Enter, Ctrl+X)
> e rode `bash preparar-servidor.sh`.

O script atualiza o Ubuntu, ajusta o fuso para São Paulo, liga as
atualizações de segurança automáticas e instala o OpenClaw.

No fim, abre o **assistente de configuração** do OpenClaw. Ele vai perguntar:

- **Qual IA usar.** Para começar de graça, use uma chave do **Gemini**
  (crie em aistudio.google.com → "Get API key"). Claude e OpenAI também
  funcionam, mas são pagos por uso.
- **Se quer instalar como serviço** (daemon). Responda **sim**: assim ele
  volta sozinho se a máquina reiniciar.
- **Quais canais conectar** (Telegram, WhatsApp...). Veja a Parte 4.

Se fechar o assistente sem querer, abra de novo com:

```bash
openclaw onboard --install-daemon
```

Para conferir se está rodando:

```bash
openclaw gateway status
```

---

## Parte 4 — Conectar o Telegram (o mais fácil)

1. No Telegram, abra o **@BotFather**, mande `/newbot`, escolha um nome e um
   usuário terminado em `bot`.
2. Ele devolve um **token** (algo como `123456:ABC...`). Cole esse token
   quando o assistente do OpenClaw pedir o Telegram.
3. Mande uma mensagem para o seu bot. Na primeira vez, o OpenClaw mostra um
   **código de pareamento**. Aprove na máquina:

   ```bash
   openclaw pairing approve telegram CODIGO
   ```

   Isso garante que **só você** fala com o agente. Nunca aprove códigos de
   pessoas que você não conhece.

**WhatsApp** também funciona: o assistente mostra um QR code para escanear
com o celular, igual ao WhatsApp Web. Use de preferência um número separado
do seu pessoal.

---

## Parte 5 — Abrir o painel (Control UI) com segurança

O painel do OpenClaw fica acessível só pela própria máquina. Para abrir no
seu navegador, use um **túnel SSH** — assim nada fica exposto na internet.

1. Na máquina, rode `openclaw dashboard` e veja o endereço que ele mostra
   (normalmente `http://127.0.0.1:18789` — confira o número da porta).
2. No **seu computador**, abra outro terminal e rode (troque `18789` se a
   porta for outra):

   ```bash
   ssh -i sua-chave.key -L 18789:127.0.0.1:18789 ubuntu@SEU_IP_PUBLICO
   ```

3. Com esse terminal aberto, acesse no navegador o endereço que o
   `openclaw dashboard` mostrou.

---

## Cuidados importantes

- **O agente executa comandos de verdade na máquina.** Por isso ele fica
  numa máquina separada, sem seus arquivos pessoais. Não coloque nela senhas
  de banco, cartões ou chaves que você não quer que ele use.
- **Mensagens que chegam são como estranhos falando.** Deixe o pareamento
  ligado e só aprove você mesmo.
- **Não abra a porta do painel no painel da Oracle.** Use sempre o túnel SSH.
- **Limite de gasto na IA:** se usar Claude ou OpenAI, defina um limite de
  gasto mensal no site da IA. Um agente ligado 24 h pode gastar sem você ver.
- **Máquina parada demais:** a Oracle pode encerrar máquinas grátis quase
  sem uso por vários dias. Se acontecer, crie de novo e rode este guia.
- **Guarde o arquivo `.key`.** Sem ele você não entra mais na máquina.

## Comandos úteis

| Para quê | Comando |
| --- | --- |
| Ver se está rodando | `openclaw gateway status` |
| Abrir o painel | `openclaw dashboard` |
| Configurar de novo | `openclaw onboard --install-daemon` |
| Aprovar quem fala com o agente | `openclaw pairing approve <canal> <código>` |
| Atualizar o OpenClaw | `curl -fsSL https://openclaw.ai/install.sh \| bash` |
