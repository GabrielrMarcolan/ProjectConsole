# LSH DATA BANK — Guia do Jogador

**Versão 10.24.1** · Este guia é para quem vai **jogar**. Ele explica o que cada parte do app faz e como usar o bot do Discord junto com ele.
(As instruções técnicas — build, banco de dados, servidor — estão em [README-DEV.md](README-DEV.md).)

> O app ainda está em desenvolvimento: algumas regras e telas podem mudar. Na dúvida sobre uma regra, **o Mestre (GM) decide**.

---

## Sumário

1. [Instalar e entrar](#1-instalar-e-entrar)
2. [A tela principal](#2-a-tela-principal)
3. [Operações e BP](#3-operações-e-bp)
4. [Mapa de Operações](#4-mapa-de-operações)
5. [Fichas (personagem)](#5-fichas-personagem)
6. [Batalha](#6-batalha)
7. [Pesquisa](#7-pesquisa)
8. [Recursos, Dados e Arsenal](#8-recursos-dados-e-arsenal)
9. [Mensagens, grupos e esquadrões](#9-mensagens-grupos-e-esquadrões)
10. [Notificações](#10-notificações)
11. [Documentos](#11-documentos)
12. [Preferências (visual)](#12-preferências-visual)
13. [Console (comandos digitados)](#13-console-comandos-digitados)
14. [Bot do Discord](#14-bot-do-discord)
15. [Dúvidas comuns](#15-dúvidas-comuns)

---

## 1. Instalar e entrar

1. Rode o **LSH-Setup.exe** que o GM te mandou. Ele instala o app e cria o atalho no Menu Iniciar (e na área de trabalho, se você marcar).
   Para atualizar, é só rodar o Setup novo por cima — ele substitui a versão antiga.
   **Desde a 10.22 o app se atualiza sozinho:** quando o GM publica uma versão nova, aparece o botão verde **⬆ UPDATE** no canto de baixo, à direita. Clique: o app baixa o instalador, confere que é o mesmo arquivo que o GM publicou, instala e abre de novo. (Clicar no número da versão, ao lado, também abre essa janela.)
2. O banco de dados fica num servidor privado. Você precisa do **Tailscale** instalado, logado e aprovado pelo GM na rede do grupo.
3. Na primeira vez, clique em **DATABASE CONNECTION SETTINGS** na tela de login e preencha os dados de conexão que o GM te passar.
   A senha do banco fica guardada no Gerenciador de Credenciais do Windows, não em arquivo.
4. Entre com o **usuário e senha** que o GM criou para você. Marque a opção de lembrar o login, se quiser.

Se aparecer **NO CONTACT**, o app não alcançou o banco: confira se o Tailscale está ligado e digite `DATABASE CONNECT` no console para testar de novo. A mensagem de erro diz em qual etapa falhou (rede, porta, certificado ou login).

Se o GM desativar a sua conta, o app avisa e encerra a sessão.

No alto da tela de login há duas opções: **🌐 MAIN DATABASE** (o banco de verdade, onde todos jogam) e **🧪 TEST COPY**. Deixe sempre em **🌐 MAIN DATABASE**. A **🧪 TEST COPY** é do GM: uma cópia do banco só no PC dele, para testar novidades antes de liberar para vocês. Nada do que acontece nela aparece para os jogadores.

Se a tela de login disser **DATABASE UPDATE NEEDED**, esta versão precisa que o **GM** atualize o banco primeiro. Espere o GM (até lá, a versão anterior continua funcionando).

---

## 2. A tela principal

À esquerda fica o menu de páginas, na ordem do jogo: operação → mapa → batalha → fichas → pesquisa, depois conversa e registros, e PREFERENCES por último. Você só vê as páginas que pode usar:

| Página | Para que serve |
|---|---|
| **OVERVIEW** | Resumo: notificações não lidas, estado da operação, console. |
| **OPERATIONS** | A operação ativa: participar, sair, histórico, esquadrões. |
| **OPERATIONS MAP** | O mapa de territórios: reconhecimento, conquista, defesa, extração. |
| **BATTLE** | Só aparece **enquanto o GM roda uma batalha** na sua operação. |
| **FICHAS** | Suas fichas de personagem (as mesmas do bot do Discord). |
| **RESEARCH** | Sua árvore de pesquisa pessoal, paga com DADOS. |
| **MESSENGER** | Mensagens diretas, grupos e chats de esquadrão. |
| **DOCUMENTS** | Arquivo de documentos do LSH (lore, relatórios, fichas de pessoal...). |
| **RESOURCES** | Seus Recursos/Dados e o Arsenal (equipamento). |
| **NOTIFICATIONS** | Avisos do sistema (recompensas, pesquisa pronta, itens quebrados...). |
| **PREFERENCES** | Tema visual, efeito de TV antiga (CRT) e a ligação com o seu Discord. |

**ADMINISTRATION** aparece para contas com credencial (clearance) 4 ou mais.

Na barra de baixo aparece o que o app está fazendo agora (ex.: `SENDING MESSAGE`). Se um pedido ainda estiver em andamento, o próximo entra na fila e roda logo em seguida — você não precisa clicar de novo.

---

## 3. Operações e BP

Uma **operação** é uma sessão de jogo. Só existe uma ativa por vez, e quem abre e fecha é o GM.

- Quando o GM abre a operação, quem foi marcado como presente recebe **1 BP** (ponto de operação) para gastar no mapa.
- **O BP vale só para aquela operação.** O que você não gastar some quando a operação fecha.
- Chegou atrasado? Use **REQUEST TO JOIN** na página OPERATIONS. O GM aprova ou recusa.
- Precisa sair? Use **LEAVE**. Quem sai de uma operação **não pode voltar** nela.
- **OPERATION HISTORY** mostra as operações passadas e o que aconteceu em cada uma.
- A operação pode ter um **líder** (um jogador ou um NPC do GM).

Quando a operação fecha:
- seus itens com durabilidade se desgastam (veja [Arsenal](#8-recursos-dados-e-arsenal));
- uma batalha que ainda estiver aberta termina.

---

## 4. Mapa de Operações

O mapa mostra os territórios (lotes). Cada um pertence a alguém:

- **LSH** — nosso território.
- **NEUTRO** — ninguém controla.
- **GOVERNO** e **ORGANIZAÇÃO INIMIGA** — escondidos até você fazer reconhecimento.

Como usar o mapa:
- **Roda do mouse** dá zoom.
- **Arrastar** move o mapa.
- **CENTER MAP** recentraliza.
- **Passar o mouse** num lote mostra o dono e a missão dele.
- Clique num lote para selecioná-lo. Depois escolha a ação e aperte **PERFORM ACTION**.

### Ações (custam BP)

| Ação | O que faz | Custo |
|---|---|---|
| **QUEUE MANUAL RECON** | Investiga uma missão. Ela aparece **na próxima operação**. Só uma vez por operação. | 1 BP |
| **RECON GOVERNMENT** | Revela **todos** os lotes do Governo nesta operação. | 1 BP |
| **RECON ENEMY ORG** | Revela **todos** os lotes inimigos nesta operação. | 1 BP |
| **CONQUER** | Conquista um lote cuja missão foi concluída. Ele passa a ser do LSH. | 1 BP |
| **DEFEND** | Defende um lote do LSH que faz fronteira com Governo ou Inimigo. | 1 BP |
| **EXTRACT** | Extrai os recursos de um lote já conquistado. | 1 BP |

Regras importantes:
- Só dá para agir em lotes **vizinhos do território do LSH**.
- Só quem está **presente** na operação pode agir.
- A missão **AUTO** de cada operação é sorteada de graça quando ela abre.
- **COMPLETE MISSION** é só do GM: ele decide se a missão deu certo.
- Missões não resolvidas podem **se mover** de lugar no começo da operação seguinte. O risco de isso acontecer sobe a cada vez (BAIXO → MÉDIO → ALTO → EXTREMO).
- Quando uma missão é concluída, **todos os presentes** recebem a recompensa em Recursos/Dados, se ela tiver uma.
- O que o reconhecimento de facção revela **não passa** para a próxima operação.

O briefing da operação também é postado no Discord pelo canal de missões.

---

## 5. Fichas (personagem)

Fichas são compartilhadas entre o **app** (página FICHAS) e o **bot do Discord** (`!ficha`). Mudou num lugar, muda no outro.

**Ligue seu Discord ao app** (uma vez só). Isso liga suas fichas, as menções de "sua vez" e o `!iniciativa` à sua conta:
1. Em **PREFERENCES**, aperte **LINK DISCORD**. O app mostra um código de 6 letras.
2. No Discord, digite `!vincular CÓDIGO`, em qualquer canal ou numa mensagem direta para o bot.
   O bot apaga a mensagem do canal, para o código não ficar à vista.
3. Pronto: em alguns segundos o app mostra "Linked".

O código vale **uma vez só**, por **10 minutos**. Não dá mais para digitar o ID à mão: assim ninguém consegue se passar por outra pessoa e mexer nas fichas dela. **UNLINK** desfaz a ligação. Se a sua conta do Discord já estiver ligada a outra pessoa, peça ao GM para desfazer.

### 📨 Mudar a ficha é um pedido ao GM

Desde a 10.23, **mudar a ficha** (atributos, poderes, dados custom), **criar** uma ficha nova ou **apagar** uma vira um **pedido ao GM**:
- Na página FICHAS, faça as mudanças e aperte **📨 SEND TO THE GM**. A ficha **não muda ainda**: aparece uma linha amarela *⏳ Waiting for the GM: VIGOR 2 → 3...* (**TAKE BACK** desiste do pedido).
- O GM aceita (**ACCEPT**) ou recusa (**DENY**, às vezes com um recado). Você recebe uma notificação nos dois casos. Aceitou: a ficha muda na hora.
- Um pedido novo para a mesma ficha **substitui** o que estava esperando.
- **📨 MY REQUESTS** mostra os seus pedidos e o que o GM decidiu.
- No Discord é igual: `!ficha editar`, `!ficha criar`, `!ficha deletar`, `!poder` e `!dados ...` mandam um **pedido** (o bot responde *📨 Pedido enviado ao mestre*).
- Continua com você, sem pedido: os botões de **VIDA / FV** (fora da batalha), a ficha principal **★**, a **imagem do pino** e o **inventário** (equipar, usar, dar para a pesquisa).

### 📊 Por que os números são esses

Na página FICHAS, **📊 WHY THESE NUMBERS** (aperte **SHOW**) explica cada número da ficha, com de onde vem cada parte:
- **VIDA / FV máximas**, **MOVIMENTO** e os **dados dos atributos**: a conta base + cada pesquisa e cada item equipado que muda (ex.: `VIDA max 37 = 30 base +3 Biologia Sobre-Humana +4 Colete Tático`);
- bônus de **ACERTO**, de **esquiva / bloqueio**, de **iniciativa** e o que **reduz o dano** que você leva;
- o seu **👊 soco** e quanto ele tira;
- a lista das suas **pesquisas** (o que cada uma faz), dos **itens equipados** e, durante uma batalha, das **condições** que estão em você agora.

As pesquisas só valem na **ficha principal (★)**.

### O que tem numa ficha

- **Atributos:** VIGOR, TÉCNICA, MENTE e NÚCLEO, cada um de 0 até o **limite do GM** (começa em 4).
  - O GM muda o limite nas configurações da campanha. **Só o GM sobe atributos** (é o "level up"); nenhuma pesquisa dá pontos de atributo.
  - Uma ficha antiga com um valor acima do limite pode mantê-lo ou baixar, mas não subir mais.
  - O dado de cada atributo é **(atributo + 1)d20**. Exemplo: VIGOR 3 rola 4d20.
- **VIDA** máxima = 10 + 10 × VIGOR.
- **FORÇA DE VONTADE (FV)** máxima = 10 + 10 × MENTE.
- As pesquisas somam bônus na sua **ficha principal (★)**: VIDA, FV, movimento, pontos de poder e dados dos atributos (ex.: `3d20+2`). A página FICHAS mostra a linha **PESQUISA** e o `!ficha` mostra **🔬 Pesquisa**.
- VIDA e FV podem passar do máximo (sobrevida); o mínimo é 0.
- **Poderes:** Emissor, Intensificador, Manipulador e Acumulador. Você distribui **pontos de poder**:
  - O NÚCLEO dá os pontos, como experiência: **toda vez que ele sobe**, você ganha a diferença.
  - Baixar o NÚCLEO (pesquisa, GM) **nunca tira** pontos. Subir de novo dá pontos de novo.
  - No máximo **10 pontos no total** e **3 num mesmo poder** (Expansão de Manifestação dá +1 ponto e deixa 4 num poder).
- **Equipamentos:** cabeça, torso, pernas, botas, luvas, arma e apetrechos. Você equipa pelo **🎒 INVENTÁRIO** (logo abaixo, na página FICHAS): só o que a ficha tem.
- **Movimento:** blocos por turno na batalha = **3 + (VIGOR + TÉCNICA) ÷ 2**, arredondado para baixo. Com 0 e 0 são 3 blocos; com 4 e 4, 7. Só o GM pode dar bônus.
- **Dados custom:** rolagens extras como `1d8+2`, `2d6-1d4` ou `d20`.
  - Pode usar **atributos** na fórmula: `1d2+VIGOR`, `NÚCLEOd4` (NÚCLEO dados de 4 faces), `1d6+MENTE/2` (metade, para baixo), `1d4+TÉCNICA*2`. Também vale abreviado: `VIG`, `TÉC`, `MEN`, `NÚC`. O número é o da ficha de quem rola, na hora da rolagem: com VIGOR 3, `1d2+VIGOR` rola 1d2+3.
  - Cada uma tem um modo:
  - **quantitativo** soma tudo;
  - **qualitativo** fica com o melhor dado e soma os números fixos.
  - Limites: até 100 dados por parcela, até 1000 faces e números fixos até 100000.
  - Um dado **negativo** (ex.: `-1d4`) **cura** em vez de dar dano.
- Um dado custom pode ter um **CUSTO**, pago quando é usado na batalha:
  - só FV, como antes: um número (`3`), um dado (`1d4`) ou com atributo (`1+MENTE/2`);
  - ou **partes que dizem o que tiram**, separadas por vírgula: `2d3 VIDA, 1d3 FV, 3d3+VIGOR FV` (tira 2d3 de VIDA e 1d3 + 3d3+VIGOR de FV). Para quem gasta a própria vida no poder.
  - Um custo de VIDA **nunca te derruba**: se ele te deixaria com 0 de VIDA, o app recusa e nada é gasto.
- As condições do GM também aceitam atributos no dano e no teste (ex.: `1d20+VIGOR`): vale o atributo de quem está com a condição.

### 🎒 Inventário (itens da ficha)

Na página FICHAS, cada ficha tem um **INVENTÁRIO**: as armas, equipamentos, apetrechos, consumíveis e materiais que ela **tem**. Quem dá os itens é o **GM** (o loot das missões); você recebe uma notificação quando ganha um.

- **EQUIP / TAKE OFF** (ou dois cliques no item): veste ou tira. Um item por lugar (a arma nova troca a anterior), até **2 apetrechos**. Você **só equipa o que a ficha tem** — não dá mais para digitar um equipamento (nem pelo `!equipamentos`).
- Um item equipado faz efeito na hora:
  - uma **arma** (ou outro item com ataque) aparece entre os seus dados na batalha, com o nome dela;
  - **bônus** enquanto estiver equipado: + VIDA ou + FV máximas, + MOVIMENTO, + ACERTO em todos os ataques e **RESISTÊNCIA** (física, de arma, de poder).
- **USE** gasta um **consumível** (kit médico, estimulante...): devolve VIDA / FV ou tira uma condição.
- **GIVE TO RESEARCH**: dá o item para a pesquisa. Ele sai do inventário e os **RESOURCES / DATA** dele (o GM define) vão para a conta do jogador da ficha.
- **Usos e duração** (10.23): um item pode ter **usos** e durar **N operações** — a coluna STATE mostra quanto falta (`2 uses left · 1 op left`).
  - Um uso é um **USE**, ou o ataque do item usado numa batalha. O último uso gasta o item.
  - Cada operação de que você participa gasta 1 da duração; no zero o item some (você recebe uma notificação).
- **Itens do Arsenal = itens do inventário** (10.23.1): todo item do **Arsenal** (página RESOURCES) é também um item do catálogo, com regras de verdade, e os dois lados ficam iguais (nome, descrição, usos, duração). Os de fábrica:
  - **armas de fogo**: 1d6 (pequeno calibre, alcance 6), 1d8 (médio, alcance 8), 1d12 (grosso, alcance 8), ACERTO `1d20+TÉCNICA`;
  - **armas brancas**: 1d4, 1d6 ou 1d10 + VIGOR ÷ 2, só em quem está **colado** (a pesada acerta com `1d20+VIGOR`); **arma de choque**: 1d4 colado + **ATORDOADO** 1;
  - **proteção corporal** leve / mediana / pesada: resistência a FÍSICO e ARMA (1 / 2 / 3; a pesada também PODER 1), a mediana −1 e a pesada −2 de MOVIMENTO;
  - **máscara de gás**: **imune a ENVENENADO**; **supressor de energia escura**: resistência a PODER 2;
  - **rádio**: +2 na **iniciativa**; **GPS**: +2 em testes de MENTE; **notebook**: +3 em testes de TÉCNICA; **câmera**: +2 em MENTE e enxerga +1 bloco na névoa; **lanterna**: enxerga +2 blocos na névoa;
  - **granada de sinestesia**: área (raio 1, alcance 5), 1d4 + ATORDOADO 1, **um uso**.
  - O GM ajusta os números no catálogo. Itens também podem dar **+ num atributo nos testes**, **+ iniciativa**, **+ visão na névoa**, **imunidade a condições** e ter **alcance** (1 = só colado).
- **Itens comprados** (10.24): o que você compra no **Arsenal** já entra direto no inventário da ficha (é com ele que você vai para a batalha). Ele é um item como qualquer outro — a única diferença é que alguns têm **duração** ou **usos**.
- **STORAGE** (10.24): abre RESOURCES > STORAGE com esta ficha escolhida, para guardar itens (veja a seção 8).
- **LOAD**: itens com **cargas** escolhem com o que estão carregados. Exemplo, o **Revólver de Sangue**:
  - ele crava espinhos na mão de quem o usa e faz as balas do sangue dele: **na primeira vez que é usado em cada batalha**, o dono perde VIDA (uma vez por batalha);
  - o sangue carregado tem a propriedade que o dono escolher (ácido envenena, fervente queima, coagulante prende, denso pesa mais...);
  - **trocar o sangue custa VIDA de novo**, na hora da troca.

### 🖼 Imagem do pino

Para diferenciar os pinos no mapa, cada ficha pode ter a **sua imagem**. Na página FICHAS, aperte **🖼 PIN PICTURE** (ao lado do nome da ficha):
- **ICONS**: um ícone da galeria (lobo, dragão, caveira, raio...) numa cor;
- **PICTURE**: a sua foto de perfil, ou **qualquer imagem** — você move e dá zoom embaixo do círculo, como na foto de perfil.

No mapa, a imagem fica dentro do anel; o anel continua com a cor do lado (jogador, aliado, inimigo). **INITIALS** volta para as iniciais.

### Ataques (mira na batalha)

Na página FICHAS você pode transformar um dado custom em **ataque**. Clique no botão de ataque do dado e escolha o **tipo**. Cada tipo mostra só as opções que usa (marque **ALL OPTIONS** para misturar tudo):

| Tipo | O que é | Opções principais |
|---|---|---|
| **projétil** | um tiro até um bloco: para no primeiro que encontrar | alcance, largura, colisão, explosão no impacto |
| **linha** | feixe ou **onda** na direção do mouse: acerta todos no caminho | alcance, **largura** (onda d'água: alcance 6, largura 3) |
| **cone** | abre a partir de você | tamanho; alcance = a quantos blocos ele começa |
| **área** | cai num bloco e acerta a forma em volta | alcance, forma (círculo, quadrado, cruz...), tamanho |
| **corrente** | acerta alguém e salta para os mais perto | saltos, distância de cada salto |
| **colocação** | deixa algo no chão por algumas rodadas | zona, armadilha ou barreira; rodadas |

- **Alcance** (mínimo e máximo, em blocos).
- **Largura** (1, 3, 5...): a faixa que o tiro varre. Largura 3 = uma onda de 3 blocos; um projétil largo para na primeira fileira que tiver alguém e acerta todos dela.
- **Trajetória:**
  - **reta** — paredes bloqueiam e precisa de linha de visão;
  - **arco** — passa por cima de paredes e pessoas.
- **Colisão:** para no primeiro, atravessa (até N alvos) ou ignora.
- **Área do impacto:** único, círculo, quadrado, cruz, cone, trajeto inteiro ou linha transversal.
- **Afeta:** todos, só inimigos ou só aliados.
- **HITS YOU** (acerta você também, 10.23 — poderes instáveis): coluna da tabela de dados.
  - **—**: nunca acerta você (o normal).
  - **IN ITS AREA**: acerta você também quando você está **dentro da área** (uma explosão no seu pé).
  - **ALWAYS**: toda vez que você usa, o golpe **volta em você** (o DANO é rolado de novo para você). Um DANO **negativo** cura você também.
- **Persistência** (rodadas no mapa):
  - **ZONA** — dá dano em quem começa o turno dentro;
  - **ARMADILHA** — dispara no primeiro que pisar nela;
  - **BARREIRA** — bloqueia como uma parede.

Um dado **sem ataque** pode ser rolado contra qualquer alvo, sem mira.

Todo dado custom se lê **ataque primeiro, depois dano** (a tabela da página FICHAS segue essa ordem):
- **TIPO**: FÍSICO, ARMA ou PODER. As pesquisas de poder e de armas usam isso (ex.: Compreensão da Manifestação dá +1 no ACERTO dos poderes).
- **ACERTO**: o dado para acertar (padrão `1d20`). Use o atributo do golpe: soco `1d20+VIGOR`, poder `1d20+NÚCLEO`, arma `1d20+TÉCNICA`. Quem é atacado reage contra ele.
- **DANO**: o dano do golpe (um dado negativo, como `-1d4`, cura e não tem ACERTO).
- **ON HIT** (ao acertar): a condição que o golpe deixa em quem ele acerta, e por quantas rodadas (ex.: `ENVENENADO 2`, `QUEIMANDO 1`). Vazio = nenhuma. O app guarda **quem** causou: é assim que Contágio e Necrose funcionam sozinhas. No Discord: `!dados condicao <ficha> <dado> ENVENENADO 2`.
  - **Toxina Celular**: faça um dado corpo a corpo com ON HIT `ENVENENADO 2` e custo de **1 FV**.

Na batalha, a lista de dados mostra cada ataque assim: `soco  🎯 1d20+2 → 💥 1d6+2` (já com os seus atributos e pesquisas). Ao atacar, o app rola **só o ACERTO**. Quem foi atacado escolhe a reação, e **só então o DANO é rolado** (se acertou), já com o bloqueio, as pesquisas e a resistência dos itens descontados (veja **Reações** abaixo). Os botões VIGOR / TÉCNICA / MENTE / NÚCLEO mostram o dado de verdade, com os bônus de pesquisa (ex.: `TÉCNICA (4d20+2)`).

---

## 6. Batalha

A batalha acontece num mapa quadriculado. A página **BATTLE** aparece sozinha quando o GM inicia uma batalha na sua operação. Mesmo minimizado, o app avisa quando chega **a sua vez**.

### Início: iniciativa
Quando o GM aperta START BATTLE, cada jogador rola **1d20** de iniciativa. Para rolar, aperte **🎲 ROLL INITIATIVE** no app ou digite `!iniciativa` no Discord. A batalha começa quando todos rolarem. O GM pode rolar por quem estiver ausente.

### A tela da batalha
- **TURN ORDER** flutua em cima do mapa: arraste pelo título e feche/abra com **–** (ele lembra onde você deixou). Clique num nome para achar o pino; dois cliques abrem os detalhes.
  - O título mostra a **rodada** (`TURN ORDER · ROUND 2`). Cada pino é um cartão: a bolinha com as iniciais na cor do lado (azul jogador, verde aliado, vermelho inimigo), a iniciativa (`⚡17`, ou `🎲 ?` se ainda falta rolar), o estado (**OK**, **HURT**, **DOWN**), a barra de VIDA (quando você pode ver) e as condições.
  - **Quem age agora** brilha, tem a etiqueta **▶ NOW** e mostra o que sobrou do turno (`⚔ ACTION READY · 👣 4 BLOCKS`). O próximo tem **NEXT**. Quando o turno passa, o cartão novo pisca e a lista rola até ele. Quem caiu fica cinza.
- Embaixo da rodada, no topo da tela, ficam as **últimas 3 ações**, curtinhas (`💥 Kai hit Thug with soco: 4 damage`, `☠ Thug is DEFEATED`), sem cobrir o mapa.
- **📜 LOG** (ao lado de FIT MAP) abre tudo o que aconteceu na batalha numa janela.
- **Dois cliques num pino** abrem os detalhes dele numa janela.
- O seu painel (**YOU**) mostra só o essencial: VIDA, FV e o que sobrou do turno. Durante a luta quem cuida da VIDA / FV é o app (e o GM corrige): os botões −5 / +5 somem até a batalha acabar. Explicações de como usar cada tela ficam no **título** da página (passe o mouse).

### No seu turno
Todo turno você tem **1 ação de movimento**, **1 ação padrão** e quantas **ações livres** quiser. O painel da batalha mostra o que sobrou (`⚔ STANDARD: READY / USED · 👣 4 BLOCK(S) LEFT`).
- **Ação de movimento:** andar até o seu MOVIMENTO em blocos. Dá para andar em partes (andar, atacar, andar o resto).
- **Ação padrão:** um **ataque** (qualquer dado seu num alvo, inclusive cura e itens) ou uma perk "**como ação**" (Engenharia Celular, Pulso Regenerativo, Purgar, Estabilizar, Simbiose, Reconstrução, Nuvem de Esporos, Imunidade Compartilhada, Doação de Fôlego, Regeneração de Tecidos). Um segundo ataque no mesmo turno é recusado.
  - **🏃 CORRER:** em vez de agir, gaste a ação padrão para andar **todos os seus blocos de novo** (botão no painel, ou `!correr`).
  - **Multimanifestação** (1x por batalha) dá uma ação padrão a mais, só para um **poder**; **Controle Simultâneo** (1x por turno, 2 FV) dá uma a mais, só para uma **arma ou item**.
- **Ações livres** (à vontade): reações (fora do seu turno), ligar/desligar a 🌿 AURA, 🦴 REFORÇO ÓSSEO, rolar testes, pedir um +3 de teste, e as perks que só mudam algo: Leitura de Campo, Supressão, Corpo Adaptável, Toxina Celular, Eficiência de Poder, Seleção Genética, Ativação de Potencial.
- Se o GM **recusar** o seu ataque, a ação padrão volta. Fora do seu turno, um ataque vira pedido ao GM e não gasta ação.
- **Mover:** arraste o seu pino. Cada bloco andado sai do seu movimento do turno.
  - Pode arrastar vários passos seguidos, rápido: o pino fica onde você soltou enquanto os passos chegam ao servidor, e o mapa se atualiza quando o último chega (desde a 10.24.1 ele não volta mais para os passos do meio).
  - Na diagonal os passos alternam 1 e 2 blocos (1º = 1, 2º = 2, 3º = 1...). Andar na diagonal nunca rende mais que andar reto.
  - **Água** e os **terrenos difíceis** que o GM criar (lama, gelo, escombros..., cada um com a sua cor) custam **2 blocos por passo** (1 com **Adaptação Orgânica**).
  - **Meia cobertura** (cerca, caixotes) não bloqueia a passagem nem os ataques.
  - **Portas**: fechada (marrom, com moldura) bloqueia como uma parede — passagem, ataques e visão. Aberta (só a moldura tracejada) é chão. Quem abre e fecha é o GM.
  - **Paredes** e pinos do lado inimigo não deixam passar.
  - Não dá para passar espremido na diagonal entre duas paredes, nem parar em cima de outro pino.
- **Rolar atributos:** botões VIGOR / TÉCNICA / MENTE / NÚCLEO.
- **Atacar:** escolha o dado custom na lista e **clique no alvo no mapa**: o dado rola nele. Todo dado mira assim, mesmo os sem forma de ataque.
  - Um ataque com forma (projétil, onda, cone...) mostra os blocos válidos. Aponte o mouse para ver quem seria atingido e clique para atacar.
  - Um dado sem forma (ex.: `soco`) acerta quem você clicar, a qualquer distância.
  - **👊 Soco**: **toda ficha** sabe socar, sem precisar de dado custom, só num alvo **colado** (1 bloco). Desde a 10.23:
    - **ACERTO `1d20 + TÉCNICA`**: a técnica faz o soco **acertar**, e no lugar certo;
    - **DANO `1d4 + VIGOR ÷ 2`**: o vigor faz o soco **bater forte**;
    - **+ ponto certo**: metade do **menor** dos dois (forte **e** no lugar certo). VIGOR 4 / TÉCNICA 4: `1d4+2+2` (5 a 8). VIGOR 4 / TÉCNICA 0: `1d4+2` (3 a 6, mas erra mais). VIGOR 0 / TÉCNICA 4: `1d4` (1 a 4, mas acerta). Mais do que isso só com poder, pesquisa ou item.
    - O seu soco aparece em **📊 WHY THESE NUMBERS**. Ele aparece na lista como **👊 Soco** e também serve para **contra-atacar** quem está colado em você. (Se você já tem um dado chamado "Soco", o padrão vira "Soco_padrão".)
  - **Atacar um bloco vazio**: clique num bloco vazio dentro do alcance (para chutar onde um inimigo escondido ou na névoa pode estar). O ataque **gasta a ação e o custo**. Se tinha alguém lá, ele é atingido — o log mostra só "**?**" e o GM resolve; se não tinha ninguém: 💨 nada.
  - Para atacar de novo com o mesmo dado, aperte **🎯 AIM**. **Esc** ou o botão direito cancela.
  - **🎲** rola o dado sem alvo (sem dano).
  - Quer um aviso antes? Em **PREFERENCES**, marque *Ask "are you sure?" after clicking an attack's target*: o app pergunta "Usar soco em Thug?" antes de rolar.
- **Ajustar VIDA/FV:** use os botões −5 / −1 / +1 / +5 da sua ficha. Todo clique conta.
- **Condições** (atordoado, sangrando...): se a sua tiver teste de resistência, aparece o botão **SAVE** durante o seu turno.

### 👣 Seguir e carregar
Clique com o **botão direito** num pino (o seu pino faz a ação):
- **👣 follows**: o seu pino **segue** aquele. Toda vez que ele anda, o seu vai junto até ficar colado nele (até o seu MOVIMENTO, sem gastar o seu turno). Andar sozinho, ou **✋ stop following**, para de seguir.
- **🫂 carries**: **carregar** alguém colado em você — um aliado, ou qualquer um que esteja caído. Dois jeitos:
  - **nas costas** (cavalinho): o carregado fica atrás, e as suas mãos ficam livres;
  - **no colo** (princesa): o carregado fica na frente, e as mãos ficam ocupadas — sem arma e sem soco (poderes ainda valem).
  - Carregar pesa: nas costas você anda **4 − VIGOR** blocos a menos por turno; no colo, **5 − VIGOR**. Nunca menos de 1 bloco. Quem tem muito VIGOR quase não sente.
  - O carregado vai junto aonde você for e não anda sozinho. **⬇ put down** (ou, o carregado, **get down**) põe no chão, num bloco do lado. Se quem carrega cair, o carregado cai junto do lado.
  - Clicar no bloco de quem carrega pega **quem carrega** (o carregado, desenhado pequeno, só é pego clicando bem nele). Arrastar quem carrega leva o carregado junto na tela.
  - Quem segue o carregado também vem junto. Carregar e seguir **continuam** quando a batalha começa ou termina (antes, todo mundo era posto no chão).
- No seu turno; fora dele, peça ao GM.

### Fora do seu turno
Você só age **no seu turno**. Se mover ou agir fora dele, isso vira um **pedido ao GM**, que aceita ou recusa.

### ✨ USAR PERK
As pesquisas que você usa na batalha ficam no botão **✨ USAR PERK** do seu painel.
- **A janela:** à esquerda, as suas perks em cartões, por árvore (com a cor dela). Cada cartão diz o tipo de uso e se ainda está disponível (`1X POR BATALHA` ou `USED`). Há uma busca no topo. À direita: o texto da perk, **o que acontece** quando você usa, só as escolhas que ela pede e um botão.
- **THE APP APPLIES IT** (quase todas): você escolhe e clica **✨ USE IT**; o app aplica **na hora**, sem esperar o GM. Vai para o log e para o canal do Discord. Exemplos:
  - **Em quem**: a lista já mostra só quem serve (um inimigo que você vê, um aliado colado em você, um aliado caído...). Se ninguém serve, o botão fica apagado e diz por quê.
  - Engenharia Celular (quanto de VIDA, 1 a 5), Estabilizar, Reconstrução, Doação de Fôlego, Simbiose, Purgar (qual condição), Imunidade Compartilhada, Nuvem de Esporos, Pulso Regenerativo, Regeneração de Tecidos.
  - Corpo Adaptável (qual adaptação; −3 FV), Toxina Celular (−1 FV: o próximo golpe corpo a corpo que acertar envenena), Eficiência de Poder (o próximo poder não gasta FV).
  - Seleção Genética (rerrola) e Ativação de Potencial (+5): no **seu último golpe que acertou** (o alvo leva a diferença) ou na **sua última rolagem**.
  - Leitura de Campo e Supressão: escolha o inimigo.
- **GM APPROVES · +3 ON A TEST** (Aprimoramento Estrutural, Adaptação Orgânica, Cálculo Instantâneo): escolha o teste e escreva para quê. Aprovado, o **+3 entra sozinho na sua próxima rolagem** daquele atributo (botões do seu painel).
- **REACT! BOX** (Reação Instintiva, Cálculo Instantâneo, Pele de Aço): aparecem na janela só para consulta; são usadas no quadro ⚔ REACT! quando te atacam.
- **Botões próprios** no seu painel, sem o GM:
  - **🌿 AURA** (Aura de Regeneração): liga e desliga quando quiser, sem gastar o turno. Ligada, cura os aliados a até 2 blocos no turno deles e custa **1d3 FV** no começo de cada turno seu (sem FV, ela desliga). No Discord: `!aura on` / `!aura off`.
  - **🦴 REFORÇO ÓSSEO**: aparece depois que você leva um golpe e mostra quanto ele anula (até 3 × VIGOR do último golpe, já com bloqueio e reduções). 1x por batalha. No Discord: `!osseo`.
- **Automáticas, sem botão**: Órgãos Adaptados (o veneno e o gás não fazem nada nas primeiras 1 + VIGOR vezes da batalha, depois 1, 2, 3...), Olhos de Águia (a névoa abre 2 blocos em volta de você mesmo atrás de parede), Intensidade (+2 de dano e +1 de alcance no poder escolhido: ao pesquisar, escolha um dado seu do tipo PODER; quem já tinha, escolhe na página RESEARCH com **PICK THE POWER**).
- Só **Aprimoramento de Poder** continua combinado com o GM (ele decide o que o seu poder ganha).
- As de **1x por batalha** voltam numa batalha nova; **1x por operação** só na próxima operação. Quem está caído (0 VIDA) não usa perks.
- Só valem as pesquisas da sua **conta ligada ao Discord**, no pino da sua **ficha principal (★)**.
- No Discord: `!perk` mostra as suas pesquisas desenhadas como a árvore do app. Na batalha vem um menu ✨: escolha a perk e responda o que ela pergunta (em quem, qual, quanto). Atalhos: `!perk engenharia | Ally 3`, `!perk purgar | Kai ENVENENADO`, `!perk corpo | FILTROS`, `!perk potencial | dano`, `!perk estrutural | vigor caindo do prédio`.

### Dano
O dano que **jogadores** rolam fica esperando o GM **ACEITAR** ou **RECUSAR** antes de valer. O GM passa os turnos com NEXT TURN.

### Reações: esquiva, bloqueio, contra-ataque
A ordem de um ataque é:
1. O atacante rola o **ACERTO**.
2. Quem foi atacado escolhe a **reação**, sem ver o ACERTO (só pela descrição do mestre). O valor dela é a dificuldade (DT) que o ACERTO precisa vencer.
3. Só agora o **DANO** é rolado, se o ataque acertou. Uma esquiva que deu certo nem rola o dano.
4. Saem do dano, nesta ordem: o bloqueio, as pesquisas de quem apanha e a **resistência dos itens** (veja abaixo). Um golpe que acertou ainda dá pelo menos 1.

Quem é atacado pode **reagir uma vez por rodada** (volta no começo do seu turno):

| Reação | Valor | Deu certo (valor ≥ ACERTO) | Falhou |
|---|---|---|---|
| 💨 **ESQUIVA** | 8 + TÉCNICA, **+5 se o teste de VIGOR der 15+** | não leva dano | leva tudo |
| 🛡️ **BLOQUEIO** | 8 + VIGOR, **+5 se o teste de TÉCNICA der 15+** | dano ÷ 2 − VIGOR (mínimo 0) | dano − (1 + VIGOR ÷ 2) (mínimo 1) |
| 🔁 **CONTRA-ATAQUE** | 8 + (VIGOR + TÉCNICA) ÷ 2 | leva o golpe **e revida** com um dado seu | só leva o golpe |
| 😶 nenhuma | — | — | leva tudo (a reação fica guardada) |

- O **teste** é o dado do próprio atributo (o mesmo do botão VIGOR / TÉCNICA da ficha). **Empate é de quem defende.**
- Quando te atacam, aparece o quadro **⚔ REACT!** no app e uma menção no canal de batalha do Discord. Responda no app ou com `!reagir`.
- **Você não vê o ACERTO de quem te ataca** (nem o dano): ouça a descrição do mestre e decida. O número só aparece depois que você reage, na linha do resultado (ex.: `ESQUIVA 12 vs ACERTO 14 — falhou`). Os outros jogadores também não veem antes.
- Os botões mostram só o resultado: **ESQUIVA 11 (16)** quer dizer 11, ou 16 se o teste der 15+. Embaixo, uma linha lembra a diferença: esquiva = sem dano; bloqueio = menos dano, mesmo se falhar; contra = leva o golpe e revida.
- **Atacante escondido**: não dá para reagir.
- **Flanqueado** (dois inimigos em lados opostos, colados em você): antes de reagir, um teste de TÉCNICA ≥ 10 + a TÉCNICA do melhor flanqueador. Falhou: perde a reação.
- **Jogador contra jogador** funciona igual. O dano de um jogador continua esperando o GM aceitar, já com a reação aplicada.
- O GM reage pelos inimigos e aliados (na hora de aceitar o seu ataque). Os inimigos atacam pelo quadro **⚔ COMMAND** do GM: ele escolhe o inimigo, um ataque salvo nele (nome, ACERTO, DANO, se quiser uma forma como cone ou onda, e o **ON HIT**, como `ENVENENADO 2`) e clica no alvo no mapa. Você reage do mesmo jeito.
- **Aliados** (os NPCs do seu lado) também reagem: quando um inimigo ataca um aliado, o golpe espera o GM escolher a reação dele (ESQUIVA, BLOQUEIO, CONTRA, ou a Pele de Aço / Cálculo Instantâneo / Reação Instintiva de um aliado com ficha) no quadro **REQUESTS & REACTIONS**. Inimigos atacados pelos aliados do GM levam o golpe na hora.
- **De onde veio**: toda condição pode mostrar a origem (passe o mouse no nome, ou `!batalha`): quem causou (um inimigo, um jogador) ou o que o GM escreveu (gás, armadilha, um item). Um inimigo escondido aparece como "?".
- Se você demorar, o GM pode aceitar sem esperar: conta como **sem reação**.
- Te atacaram **duas vezes** antes de você reagir? O quadro REACT! mostra os dois. Depois que você reage ao primeiro, o segundo só deixa **😶 NO REACTION**: os outros botões ficam apagados e o quadro diz por quê. No Discord, `!reagir nada`. (Com **Processamento Acelerado**, a 2ª reação continua valendo se você tiver os 2 FV.)
- Quem não pode reagir (atacante escondido, reação já usada na rodada) leva o dano na hora. Num ataque em área, todos esses levam **o mesmo dano**; quem reage rola o seu depois da reação.
- **Resistência dos itens**: o GM coloca na ficha quanto os seus itens (armadura, escudo...) aguentam de golpes **FÍSICOS**, de **ARMA** e de **PODER** (página FICHAS, linha RESISTÊNCIA, ou `!equipamentos <ficha> resistencia <tipo> <n>`). Cada golpe daquele tipo perde esse tanto, depois da reação.
- Pesquisas ajudam: Reflexos Aprimorados (+1 ESQUIVA), Aprimoramento Estrutural (+3 BLOQUEIO), Anatomia Sobre-Humana (+1 BLOQUEIO e o bloqueio que falha reduz 1 a mais), Expressão Adaptativa (+2 nas duas), Leitura de Campo (você não pode ser flanqueado).
- Pesquisas de reação:
  - **Processamento Acelerado**: uma **2ª reação** na mesma rodada, que custa **2 FV**.
  - **Consciência Total**: você reage até a atacantes **escondidos**.
  - **Reação Instintiva** (1x por batalha): marque ⚡ no quadro REACT! (ou `!reagir esquiva instintiva`). A esquiva ou o bloqueio **dá certo sem rolar**; a esquiva te leva 1 bloco para longe do atacante, o bloqueio empurra o atacante 1 bloco (quem tem Densidade Corporal não é empurrado).
  - **Cálculo Instantâneo** (1x por batalha): marque 🧮 (ou `!reagir bloqueio calculo`) e a reação ganha **+3**.
  - **Pele de Aço** (1x por batalha): o botão **🛡 PELE DE AÇO** no quadro REACT! (ou `!reagir pele`) é a sua reação: **não rola nada** e o dano cai pela **metade**.
  - **Resposta Instantânea** (Reflexos Aprimorados; desde a 10.23 ela inclui o antigo *Contra-Ataque Paciente*, que deixou de ser uma pesquisa separada — quem tinha ganhou a Resposta Instantânea): além de agir primeiro na rodada 1, o seu **CONTRA-ATAQUE espera o erro**. O ACERTO é comparado à sua defesa passiva (8 + (VIGOR + TÉCNICA) ÷ 2, sem os bônus de esquiva e bloqueio). **Errou**: você não leva dano e o revide **acerta sempre**. **Acertou**: você leva o golpe normal, mas a reação **não é gasta**.
- **Meia cobertura**: um ataque em linha reta que passa por uma meia cobertura (cerca, caixotes) rola o ACERTO **duas vezes e fica com o pior** (desvantagem). Ataques **por cima** (granada, arco) não sofrem isso.
- **MARCADO** (Leitura de Campo): você e os seus aliados têm **+2 no ACERTO** contra ele, e a meia cobertura não o protege. Dura até o fim da batalha.
- **SUPRESSÃO**: o inimigo escolhido causa **metade do dano** em você por 2d2 rodadas (não soma com Pele de Aço no mesmo golpe).

### Animações no mapa
Tudo o que acontece na batalha aparece no mapa de todo mundo, ao vivo:
- **Ataque à distância**: um tiro sai de quem ataca e voa até o alvo; **corpo a corpo** (colado): um corte no alvo. Quando acerta: um estouro, o pino **treme** e o dano sobe em vermelho (`-7`). **Cura**: `+3` em verde.
- **Reações**: `💨 ESQUIVA ✓`, `🛡 BLOQUEIO ✗`, `🔁 CONTRA` em cima de quem reagiu.
- **Ataque chegando** (você precisa reagir): anéis vermelhos e `⚔ !` no pino atacado.
- **Condições**: o nome sobe do pino (ENVENENADO em verde-limão); o dano por turno também (`-2`).
- **Perks**: estrelinhas douradas e o nome da perk. **Derrotado**: um estouro vermelho e `💀 DOWN`.
- **Turno**: anéis na cor do tema em volta de quem começa. **Iniciativa**: `🎲 14`. **Teste de resistência**: `SAVE ✓ / ✗`.
- **Movimento**: o pino desliza até a casa nova. **Portas**: piscam ao abrir e fechar.
- Só aparece o que você pode ver: nada de inimigos escondidos ou na névoa. Desligue em **PREFERENCES** (*Battle map animations*).

### Regras automáticas
- **FV regenera** no começo de cada turno seu: 1d2 + metade do NÚCLEO (arredondado para baixo), até o máximo. O GM pode desligar isso.
- **Condições** contam uma rodada por vez e somem sozinhas. Algumas dão dano ou curam no começo do seu turno.
- **ENVENENADO** tira **2 VIDA** no começo de cada turno de quem está envenenado (o GM pode mudar o valor na lista de condições).
- A **VIDA dos inimigos** fica escondida. Você só vê INTACTO, FERIDO ou DERROTADO.
- Partes do mapa podem estar cobertas por **névoa**, até o GM revelar.
- Pinos ligados a uma ficha usam a VIDA da ficha. Dano no app aparece no `!stats` do Discord, e vice-versa.
- Rolagens e eventos importantes são postados no canal de batalha do Discord. No fim da batalha sai um resumo: dano causado e quem caiu.

---

## 7. Pesquisa

Página **RESEARCH**. Cada jogador tem a **própria árvore**, paga com **DADOS**.

- **5 árvores:**
  - Bioengenharia Experimental;
  - Evolução e Manifestação de Poderes;
  - Biologia Sobre-Humana;
  - Neurobiologia e Consciência;
  - Engenharia Celular.
- Cada árvore tem: raiz (nível I) → 2 ramos (II) → 4 especializações (III) → 8 finais (IV).
- Para pesquisar um item, você precisa ter pesquisado o item **anterior** a ele.
- **Toda pesquisa fica pronta na hora.** Não precisa esperar operações.
- **Custo padrão:** I = 1 DADO, II = 2 DADOS, III = 3 DADOS, IV = 4 DADOS.
- **As finais (IV) também custam 1 ponto de atributo** da sua **ficha principal (★)**, que desce 1. Cada final mostra qual: ex.: `4 DATA + 1 VIG`.
  - Bioengenharia e Biologia: VIGOR. Poderes: NÚCLEO. Neurobiologia: TÉCNICA ou MENTE. Engenharia Celular: MENTE.
  - Por quê: quem já está no limite não pode subir o atributo; a final transforma o próximo ponto que o GM der num bônus permanente. O GM pode subir o atributo de novo depois.
  - Sem Discord ligado ou sem ficha, ou com o atributo em 0, a final não pode ser pesquisada.
  - Pagar NÚCLEO não tira pontos de poder; recuperar esse ponto de NÚCLEO dá pontos de novo.
- O GM pode mudar os custos (DADOS e atributo) de cada pesquisa.
- Quando termina, chega uma notificação. Cada pesquisa diz, no detalhe, como funciona:
  - **AUTOMATIC**: o app aplica sozinho na sua ficha principal (★) e na batalha: VIDA, FV, movimento, pontos de poder, bônus e dados extras nos testes dos atributos, iniciativa, FV por turno, cura no fim da batalha, bônus contra condições, esquiva, bloqueio, dano, redução de dano, auras. O ponto de poder de Estabilidade Mutacional / Expansão de Manifestação entra na hora.
  - **USE IT IN ✨ USAR PERK: THE APP APPLIES IT**: você usa na batalha pelo ✨ USAR PERK e o app aplica na hora. **PICK THE ALLY / THE ENEMY…** diz em quem ela é usada.
  - **AUTOMATIC + ✨ USAR PERK: THE GM APPROVES, +3…**: uma parte é automática; o +3 num teste você pede, e o GM aprova.
  - **PICK IT IN THE REACT! BOX** / **TICK IT WHEN YOU REACT**: usada dentro de uma reação, no quadro ⚔ REACT!.
  - **YOUR 🦴 BUTTON** / **SWITCH IT ON / OFF (🌿 AURA)**: botões próprios no seu painel da batalha.
  - **DECIDED WITH THE GM**: você combina com o GM uma vez (só Aprimoramento de Poder).
  - Os bônus seguem a sua **conta ligada ao Discord** e ficam na ficha principal: trocar a ★ leva os bônus junto.
  - **Aprimoramento Hereditário** pergunta qual atributo ganha o dado extra nos testes.
  - **Intensidade** pergunta qual dado seu do tipo PODER ganha +2 de dano e +1 de alcance.

### Como ler a tela

- No topo: seus **DADOS** e seu **posto no laboratório**, um título que sobe conforme você pesquisa. Ele é só visual, não dá bônus.
- Logo abaixo, uma **aba por árvore**, com o progresso (ex.: `3/15`). Ela mostra quantas pesquisas estão **prontas** (`2 READY`) e ganha uma **estrela** quando você completa a árvore.
- A árvore vai da esquerda (raiz) para a direita (finais). Cada hexágono mostra o estado:
  - **aceso com ✓**: pesquisado;
  - **pulsando**, com "dados" correndo pela linha até ele: **pronto**;
  - **preço em vermelho**: faltam DADOS (`NOT ENOUGH`) ou o ponto de atributo (`NO VIG`);
  - **cadeado**: falta pesquisar o anterior.
- Clique num hexágono para ver o bônus, o que falta (✓/✕) e o que ele **desbloqueia**. Para pesquisar, dê **duplo clique** num pronto ou use o botão **UNLOCK NOW**; o app confirma o preço antes. As setas do teclado andam pela árvore.
- Quando uma pesquisa termina, ela "explode" na tela e as que ela libera brilham.

### Mudanças da 10.15 (revisão das pesquisas pelos jogadores)
Quem já tinha essas pesquisas recebe a regra nova sozinho. Se o GM tinha editado o texto de uma pesquisa, o texto dele fica.

| Pesquisa | Agora |
|---|---|
| **Leitura de Campo** (era Consciência Multidirecional) | Você não pode ser flanqueado (automático). 1x por batalha (✨ USAR PERK): marca um inimigo; você e seus aliados têm +2 no ACERTO contra ele e ele não ganha bônus de cobertura. |
| **Recuperação Acelerada** | Toda cura que você recebe cura **+VIGOR** a mais (automático: itens, aliados, aura, condições que curam, cura do fim da batalha). |
| **Eficiência Regenerativa** | No fim da batalha: 2d4 + 2 × VIGOR de VIDA **e metade da FV máxima** (automático). |
| **Reforço Ósseo** | 1x por batalha (✨ USAR PERK), depois de saber o dano: anula até 3 × VIGOR dele. |
| **Aura de Regeneração** | Aliados a até **2 blocos** recuperam 1 + metade da sua MENTE no começo do turno deles; quando você cura um aliado, você recupera metade (automático). |
| **Controle Neural** | **+2** de dano com armas (era +1). |
| **Adaptação Orgânica** | Agora automática: água não custa mais 2 blocos para você. O +3 contra o ambiente você pede ao GM. |
| **Toxina Celular / Contágio / Necrose** | ENVENENADO por 2 rodadas; Contágio dá +2 de dano por turno; Necrose +2 de dano em quem você envenenou. Desde a 10.16 Contágio e Necrose são automáticas (veja abaixo). |
| **Pulso Regenerativo** | 2d6 + MENTE, até 3 blocos. |
| **Supressão de Características Negativas** | 1x por batalha: imune a uma condição por 2 rodadas, **ou** metade do dano de um ataque específico de um inimigo até o fim da batalha. |
| Outras (Pele de Aço, Simbiose, Corpo Adaptável, Órgãos Adaptados, Intensidade...) | Só o texto ficou mais claro. |

### Mudanças da 10.16 (o app aplica sozinho)
| Pesquisa | Agora |
|---|---|
| **Contágio** | Automática: o ENVENENADO dos **seus ataques** (um dado com ON HIT ENVENENADO) dura +1 rodada e tira +2 por turno. |
| **Necrose** | Automática: quem **você** envenenou leva +2 de dano de qualquer ataque. |
| **Aura de Regeneração** | Você **liga e desliga** (botão 🌿 AURA, ação livre); ligada custa 1d3 FV por turno seu. |
| **Anatomia Sobre-Humana** | O bloqueio que falha reduz **1 a mais**, além da redução normal (já era assim; o texto ficou claro). |
| **Leitura de Campo** | A marca é escolhida no ✨ USAR PERK e aplicada pelo app: +2 no ACERTO do seu lado e sem meia cobertura. |
| **Reforço Ósseo** | Botão 🦴 depois de levar um golpe: anula até 3 × VIGOR dele (1x por batalha). |
| **Supressão de Características Negativas** | Escolha um inimigo: metade do dano dele em você por **2d2 rodadas** (automática). |
| **Pele de Aço** | Uma **reação** que não rola nada: metade do dano (1x por batalha). |

---

## 8. Recursos, Dados e Arsenal

Página **RESOURCES**. Você tem dois saldos:

- **RECURSOS** e **DADOS** — vêm de recompensas de missão e de ajustes do GM. O extrato registra cada entrada e saída.

### Arsenal
- Itens têm **nível (I–V)**, categoria (UTILIDADES, COMBATE, CONTROLE) e preço em Recursos e/ou Dados.
- Cada nível exige uma **graduação de crédito** mínima:
  RECRUTA < AGENTE < AGENTE ESPECIAL < AGENTE CHEFE < ESPECIALISTA < SUPERINTENDENTE.
- Sua graduação também limita **quantos itens de cada nível** você pode carregar (contam os itens nas suas fichas **e** os do carrinho; o que está no STORAGE não conta).
- Cada item mostra o ícone à esquerda e, à direita, o **nível** num selo colorido (**TIER I** a **V**) e o **preço**; no meio, **o que ele faz** (ataque, bônus, onde se veste), quanto **dura** e quantos **usos** tem.
- **RECURSOS** são sempre **laranja** (`R`) e **DADOS** sempre **azul** (`D`): no saldo do topo da página, no preço de cada item e no total do carrinho.
- Filtros em cima da lista: categoria, **TIER** (I…V) e **TYPE** (ARMA, EQUIPAMENTO, APETRECHO, CONSUMÍVEL, MATERIAL).
- **Durabilidade:** alguns itens duram N operações. Cada operação de que você participa gasta 1. No zero, o item some do inventário e você recebe uma notificação.

### O carrinho (seu loadout) — 10.24
- **ADD** põe o item no carrinho; **−** / **+** tira ou põe mais um. **Montar o loadout não custa nada**: nada é pago até você comprar.
- Embaixo aparece o **TOTAL** (Recursos · Dados) e quanto você tem. Se não der, ele avisa em vermelho.
- **BUY** paga o total, põe tudo no **INVENTÁRIO** da ficha escolhida em **BUY FOR** (a sua ficha principal ★ vem primeiro; ou o seu **STORAGE**) e **esvazia o carrinho**. Os itens já vão para a batalha com a ficha.
- **EMPTY CART** esvazia o carrinho (grátis).
- **Equipamento padrão:**
  - **SAVE THE CART AS MY STANDARD LOADOUT** guarda o carrinho como o seu padrão (não compra nada). A linha de baixo mostra o **preço total** do padrão.
  - **PUT MY STANDARD LOADOUT IN THE CART** põe no carrinho o que **falta** do padrão (o que as suas fichas já carregam e o que já está no carrinho ficam de fora; o resto do carrinho continua lá). Depois é só **BUY**.
  - Itens que o GM desativou, ou que a sua graduação não permite mais, ficam de fora.

### STORAGE — 10.24
Aba **STORAGE** da página RESOURCES. Escolha a ficha em cima; são três colunas:
- **o inventário da ficha**: **MINE** guarda o item no seu storage, **SHARED** no storage de todos.
- **MY STORAGE**: só seu. Fica **seguro** e **não gasta a duração** (o que está guardado não envelhece nas operações). **TAKE ▸** põe de volta na ficha.
- **SHARED STORAGE**: de todos os jogadores — qualquer um guarda e qualquer um pega (mostra quem guardou).
- Não dá para guardar nem pegar **no meio de uma batalha** (o storage fica na base).
- Se você já tinha itens comprados antes da 10.24 que não estavam numa ficha, eles foram para o seu **MY STORAGE**.

---

## 9. Mensagens, grupos e esquadrões

Página **MESSENGER**:

- **NEW MESSAGE:** conversa direta com outro operador.
- **NEW GROUP:** grupo com várias pessoas.
  - Quem criou pode apagar o grupo.
  - Qualquer membro pode sair com **LEAVE GROUP / SQUAD**.
  - Um grupo vazio é apagado sozinho.
- **Anexos:** **ATTACH**, até **4 arquivos** por mensagem e até **8 MB** cada.
  - Imagens aparecem na conversa.
  - Programas (`.exe`, `.bat`...) **não abrem direto**: o app oferece salvar.
- **Reações:** botão **☺+** numa mensagem: 👍 ❤️ 😂 😮 😢 🔥 🎲 💀
- O app mostra **quem está digitando**, quem está **online** e quantas mensagens você ainda não leu.
- Mensagens com mais de **30 dias** são apagadas automaticamente.
- **Foto de perfil** (como no WhatsApp): a foto de cada um aparece redonda na lista de contatos, no topo da conversa e, nos grupos, ao lado das mensagens de cada pessoa. Quem não tem foto aparece com as **iniciais** numa cor. Na lista, um **anel verde** em volta da foto = a pessoa está online. Escolha a sua em **PREFERENCES** (veja a [seção 12](#12-preferências-visual)).
- Quando chega uma mensagem e você não está no MESSENGER, aparece um **aviso no canto** da janela com a foto, o nome e a mensagem. Clique nele para abrir o MESSENGER. Se a janela estiver minimizada, o botão do LSH pisca na barra de tarefas.

### Esquadrões (SQUADS)
- Quem tem credencial **4 ou mais** pode criar um esquadrão e escolher o líder.
- Cada esquadrão tem o próprio chat.
- Outros jogadores pedem para entrar com **REQUEST TO JOIN**. Quem criou o esquadrão revisa os pedidos em **REVIEW MY REQUESTS**.
- Se o líder sair, o membro mais antigo vira líder. Se o último sair, o esquadrão é apagado.

---

## 10. Notificações

A página **NOTIFICATIONS** guarda avisos como:
- recompensa de missão recebida;
- saldo ajustado pelo GM;
- pesquisa concluída;
- itens que se desgastaram;
- mensagens novas.

- Os avisos aparecem em cartões, agrupados por dia (**TODAY**, **YESTERDAY**, **THIS WEEK**, **EARLIER**), cada um com um ícone e uma cor por tipo (mensagem, pesquisa, batalha, missão, recursos, arsenal, esquadrão).
- Os **não lidos** ficam destacados, com uma barra colorida e um ponto. **UNREAD** mostra só eles.
- Aviso de **mensagem** mostra a **foto de quem mandou** (com o ícone de mensagem no cantinho), como no WhatsApp.
- Clique num aviso para ler o texto inteiro. Ao abrir um aviso não lido, ele vira lido.
- O botão colorido embaixo do texto leva direto à página certa (ex.: **OPEN MESSAGES**, **OPEN RESEARCH**).
- **MARK ALL READ** marca todos como lidos.

---

## 11. Documentos

O arquivo do LSH. Cada documento tem uma **credencial (1–5)** e uma **divisão** (CONQUISTA, PESQUISA, RECONHECIMENTO ou geral). Você só vê o que a sua credencial e a sua divisão permitem.

- **SEARCH** busca por texto.
- Dê dois cliques num documento para abrir.
- **NEW DOCUMENT** cria um documento. **NEW FROM TEMPLATE** cria a partir de um modelo pronto.
- Para **editar** ou **apagar** um documento, você precisa ter a credencial dele e ser da divisão dele (ou ele ser geral).
- Documentos apagados vão para a lixeira. Só o GM restaura. Depois de 15 dias a lixeira apaga de vez.
- Criar e gerenciar **modelos** exige credencial **4+**.

---

## 12. Preferências (visual)

- **Foto de perfil:** **CHOOSE PICTURE…** escolhe uma imagem (PNG, JPEG, BMP, GIF ou WEBP). Antes de salvar você **ajusta** a foto, como no Discord: arraste para mover e use a rodinha do mouse (ou a barra ZOOM) para aproximar; o que fica dentro do círculo é a sua foto. **REMOVE** volta para as suas iniciais. Todo mundo vê a sua foto no MESSENGER e nos avisos das suas mensagens.
  - **PREVIOUS PICTURES**: as suas últimas 12 fotos. Clique numa para usá-la de novo; botão direito para esquecê-la. A atual tem o anel verde.
  - **Pop-up de mensagem nova:** liga/desliga o aviso no canto da janela quando chega uma mensagem.
- **Tema visual:** 7 paletas prontas. Você também pode criar e apagar temas seus.
- **Efeito de TV antiga (CRT):** liga/desliga e ajusta:
  - força do efeito;
  - linhas de varredura e a espessura delas;
  - granulação;
  - vinheta;
  - cor nas letras;
  - curvatura da tela;
  - som de ligar e zumbido.
- **Roda do mouse no mapa de batalha:** escolha se ela dá zoom ou rola o mapa.
- **Animações do mapa de batalha:** liga/desliga as animações de ataques, danos, reações etc.
- **Rolagem suave:** a rodinha do mouse desliza as listas e as páginas em vez de pular. As barras de rolagem são finas, arredondadas, na cor do tema (ficam mais fortes quando o mouse passa).
- **Discord:** **LINK DISCORD** liga sua conta do Discord (veja a [seção 5](#5-fichas-personagem)).

Tudo fica salvo no seu PC, menos a foto de perfil (ela fica no banco do LSH, para os outros verem).

---

## 13. Console (comandos digitados)

O console fica na aba principal. Digite `HELP` para ver a lista completa. As setas ↑ e ↓ trazem os comandos anteriores. Os mais úteis:

| Comando | O que faz |
|---|---|
| `OPEN <página>` | Abre uma página: MAP, DOCUMENTS, OPERATIONS, MESSAGES, RESOURCES, NOTIFICATIONS, PREFERENCES, BATTLE, FICHAS, RESEARCH |
| `LIST` / `SEARCH <texto>` | Lista ou busca documentos. |
| `READ <id ou título>` | Lê um documento. Também aceita `READ Modelo:42`. |
| `ADD` | Cria um documento. |
| `EDIT <id>` / `DELETE <id>` | Edita ou apaga um documento. |
| `WHOAMI` | Mostra seu nome, papel, credencial e divisão. |
| `STATUS` / `VERSION` | Estado da conexão e versão do app. |
| `THEME <nome>` / `CRT ON` / `CRT OFF` | Muda o visual. |
| `DATABASE CONNECT` | Testa a conexão com o banco. |
| `CLEAR` / `LOGOUT` / `EXIT` | Limpa o console, sai da conta, fecha o app. |

---

## 14. Bot do Discord

Digite `!comandos` no Discord para ver a lista. Os principais:

### Fichas
| Comando | O que faz |
|---|---|
| `!ficha` | Mostra sua ficha principal. |
| `!ficha criar <nome> <vigor> <tecnica> <mente> <nucleo>` | Pede uma ficha nova ao GM. Atributos de 0 até o limite do GM (4 no começo). |
| `!ficha set <nome>` | Define a ficha principal. |
| `!ficha editar <nome> <atributo> <valor>` | Pede ao GM para mudar um atributo (só da sua ficha). |
| `!ficha deletar <nome>` | Pede ao GM para apagar a ficha (só a sua). |
| `!ficha <nome>` / `!fichas [@usuário]` | Mostra uma ficha ou lista fichas. |
| `!poder <nome> <emissor> <intensificador> <manipulador> <acumulador>` | Pede ao GM para distribuir os pontos de poder (até 10, no máximo 3 em cada). |
| `!equipamentos <nome> <slot> <item>` | (GM) Escreve um equipamento. Jogadores equipam pelo app: FICHAS > 🎒 INVENTÁRIO. |
| `!equipamentos <nome> resistencia <fisico\|arma\|poder> <0-20>` | (GM) A resistência dos itens da ficha: sai de cada golpe daquele tipo, depois da reação. |
| `!stats [nome]` | Painel com botões de VIDA/FV e rolagens. Atualiza sozinho quando a ficha muda no app. |
| `!movimento [nome] [blocos]` | Vê o movimento. Só o GM muda (vira um bônus em cima de 3 + (VIGOR + TÉCNICA) ÷ 2). |

Nomes de ficha que só diferem em maiúsculas/minúsculas contam como **o mesmo nome**.

Desde a 10.23, os comandos que **mudam** a ficha (`!ficha criar / editar / deletar`, `!poder`, `!dados add / remove / modo / condicao / acerto / tipo / ataque`) mandam um **pedido ao GM** em vez de mudar na hora (veja **Mudar a ficha é um pedido ao GM**, na seção 5).

### Dados
| Comando | O que faz |
|---|---|
| `!dados` / `!dados ver <ficha>` | Mostra os dados da ficha. |
| `!dados add <ficha> <nome> <rolagem>` | Cria um dado custom (ex.: `2d6+1`, `1d2+VIGOR`). |
| `!dados remove <ficha> <nome>` | Remove um dado custom. |
| `!dados modo <ficha> <dado> <quantitativo\|qualitativo>` | Troca o modo de rolagem. |
| `!dados roll [ficha] <atributo\|dado>` | Rola um dado. Um dado de ataque rola o ACERTO primeiro e depois o DANO. |
| `!dados ataque <ficha> <dado> <tipo> [variáveis]` | Transforma o dado num ataque mirado: `projetil`, `linha` (ou `onda` = largura 3), `cone`, `area`, `corrente`, `colocacao`. Variáveis: `alcance=6 largura=3 tamanho=2 forma=circulo perfura=2 saltos=2 salto=3 duracao=2 deixa=zona afeta=inimigos minimo=2` e `por_cima` / `atravessa` / `para`. Ex.: `!dados ataque Kai onda linha alcance=6 largura=3`. `off` tira o ataque. |
| `!dados acerto <ficha> <dado> <fórmula>` | O dado para ACERTAR esse ataque (padrão `1d20`; ex.: `1d20+VIGOR`). |
| `!dados tipo <ficha> <dado> <fisico\|arma\|poder>` | O tipo do ataque (as pesquisas de poder e de armas usam). |
| `!dados condicao <ficha> <dado> <condição> [rodadas]` | A condição que o golpe deixa em quem ele acerta (ex.: `ENVENENADO 2`; `nenhuma` tira). |

### Batalha
| Comando | O que faz |
|---|---|
| `!batalha` | Mostra a batalha atual: ordem, de quem é a vez e o estado de cada um. |
| `!iniciativa` | Rola a sua iniciativa quando o GM inicia a batalha. |
| `!perk` | Suas pesquisas como a árvore do app. Na batalha, um menu ✨ pede ao GM para usar uma perk situacional. |
| `!perk <nome> \| <como/em quem>` | Atalho: pede a perk direto (ex.: `!perk seleção \| rerrolando meu teste de MENTE`). |
| `!reagir <esquiva\|bloqueio\|nada>` | Reage ao ataque que está esperando a sua reação. |
| `!reagir contra <seu dado>` | Contra-ataca: leva o golpe e, se der certo, revida com esse dado. |
| `!reagir <reação> instintiva` / `calculo` | Usa Reação Instintiva (sem rolar) ou Cálculo Instantâneo (+3) nessa reação. |
| `!reagir pele` | Pele de Aço: a sua reação, sem rolar; o dano cai pela metade. |
| `!aura [on\|off]` | Liga / desliga a Aura de Regeneração (sem nada: troca). |
| `!osseo` | Reforço Ósseo: anula até 3 × VIGOR do último golpe que você levou. |
| `!vincular <código>` | Liga a sua conta do app ao seu Discord. O código sai de PREFERENCES > LINK DISCORD. |

### Soundboard (música)
| Comando | O que faz |
|---|---|
| `!sb` | Abre o painel. As suas coleções são só suas. |
| `!sb criar <nome>` / `!sb deletar <nome>` | Cria ou apaga uma coleção. |
| `!sb addmusica <coleção> <título> \| <link ou busca>` | Adiciona uma música. |
| `!sb removermusica <coleção> <título>` | Remove uma música. |
| `!sb help` | Explica tudo, inclusive as transições entre coleções. |

### Outros
`!ping` testa o bot. `!limpar` apaga as mensagens do bot no canal (precisa de permissão).

---

## 15. Dúvidas comuns

**A página BATTLE sumiu.**
Ela só aparece enquanto o GM roda uma batalha na operação em que você está.

**Tentei mover e não aconteceu nada.**
Não era o seu turno: o movimento virou um pedido ao GM. Espere ele aceitar.

**Meu dano não entrou.**
Dano de jogador espera o GM aceitar.

**Não consigo fazer uma ação no mapa.**
Veja se:
- você está presente na operação;
- ainda tem BP;
- o lote faz fronteira com o território do LSH.

O botão explica o motivo quando não dá.

**Minha ficha do Discord não aparece no app.**
Ligue o seu Discord em PREFERENCES > LINK DISCORD e digite `!vincular CÓDIGO` no Discord (seção 5).

**Terminei uma pesquisa e nada mudou na ficha.**
Os bônus automáticos vão para a sua **ficha principal (★)** e só se a sua conta estiver **ligada ao Discord**. Veja se a ★ está na ficha certa. Bônus de batalha e os situacionais ainda são aplicados pelo GM.

**Não consigo digitar o meu equipamento.**
Desde a 10.22 você equipa pelo **🎒 INVENTÁRIO** da ficha, e só o que ela tem. Ganhou um item numa missão e ele não está lá? Peça ao GM.

**O chat ou a batalha pararam de atualizar.**
Desde a 10.22 isso se resolve sozinho em poucos segundos (a batalha também se recarrega inteira a cada 15 segundos). Se não voltar, veja se o Tailscale está ligado.

**Apareceu "ALREADY RUNNING".**
Você clicou duas vezes na mesma coisa. O app ignorou a repetição para não fazer a ação duas vezes.
