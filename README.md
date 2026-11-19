# LSH DATA BANK — Guia do Jogador

**Versão 10.13.0** · Este guia é para quem vai **jogar**. Ele explica o que cada parte do app faz e como usar o bot do Discord junto com ele.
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
2. O banco de dados fica num servidor privado. Você precisa do **Tailscale** instalado, logado e aprovado pelo GM na rede do grupo.
3. Na primeira vez, clique em **DATABASE CONNECTION SETTINGS** na tela de login e preencha os dados de conexão que o GM te passar.
   A senha do banco fica guardada no Gerenciador de Credenciais do Windows, não em arquivo.
4. Entre com o **usuário e senha** que o GM criou para você. Marque a opção de lembrar o login, se quiser.

Se aparecer **NO CONTACT**, o app não alcançou o banco: confira se o Tailscale está ligado e digite `DATABASE CONNECT` no console para testar de novo. A mensagem de erro diz em qual etapa falhou (rede, porta, certificado ou login).

Se o GM desativar a sua conta, o app avisa e encerra a sessão.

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
- **Equipamentos:** cabeça, torso, pernas, botas, luvas, arma e apetrechos.
- **Movimento:** blocos por turno na batalha = **3 + (VIGOR + TÉCNICA) ÷ 2**, arredondado para baixo. Com 0 e 0 são 3 blocos; com 4 e 4, 7. Só o GM pode dar bônus.
- **Dados custom:** rolagens extras como `1d8+2`, `2d6-1d4` ou `d20`.
  - Pode usar **atributos** na fórmula: `1d2+VIGOR`, `NÚCLEOd4` (NÚCLEO dados de 4 faces), `1d6+MENTE/2` (metade, para baixo), `1d4+TÉCNICA*2`. Também vale abreviado: `VIG`, `TÉC`, `MEN`, `NÚC`. O número é o da ficha de quem rola, na hora da rolagem: com VIGOR 3, `1d2+VIGOR` rola 1d2+3.
  - Cada uma tem um modo:
  - **quantitativo** soma tudo;
  - **qualitativo** fica com o melhor dado e soma os números fixos.
  - Limites: até 100 dados por parcela, até 1000 faces e números fixos até 100000.
  - Um dado **negativo** (ex.: `-1d4`) **cura** em vez de dar dano.
- Um dado custom pode **custar FV** (número fixo, dado ou com atributo, como `1+MENTE/2`), pago quando o dano é rolado.
- As condições do GM também aceitam atributos no dano e no teste (ex.: `1d20+VIGOR`): vale o atributo de quem está com a condição.

### Ataques (mira na batalha)

Na página FICHAS você pode transformar um dado custom em **ataque**. Clique no botão de ataque do dado e escolha:

- **Tipo:**
  - **projétil** — acerta o primeiro que estiver no caminho;
  - **linha** — atravessa;
  - **cone**;
  - **área** — lançada por cima;
  - **corrente** — salta de alvo em alvo;
  - **colocação** — deixa algo no chão.
- **Alcance** (mínimo e máximo, em blocos).
- **Trajetória:**
  - **reta** — paredes bloqueiam e precisa de linha de visão;
  - **arco** — passa por cima de paredes e pessoas.
- **Colisão:** para no primeiro, atravessa (até N alvos) ou ignora.
- **Área do impacto:** único, círculo, quadrado, cruz, cone, trajeto inteiro ou linha transversal.
- **Afeta:** todos, só inimigos ou só aliados. Você nunca acerta a si mesmo.
- **Persistência** (rodadas no mapa):
  - **ZONA** — dá dano em quem começa o turno dentro;
  - **ARMADILHA** — dispara no primeiro que pisar nela;
  - **BARREIRA** — bloqueia como uma parede.

Um dado **sem ataque** pode ser rolado contra qualquer alvo, sem mira.

Todo dado custom se lê **ataque primeiro, depois dano** (a tabela da página FICHAS segue essa ordem):
- **TIPO**: FÍSICO, ARMA ou PODER. As pesquisas de poder e de armas usam isso (ex.: Compreensão da Manifestação dá +1 no ACERTO dos poderes).
- **ACERTO**: o dado para acertar (padrão `1d20`). Use o atributo do golpe: soco `1d20+VIGOR`, poder `1d20+NÚCLEO`, arma `1d20+TÉCNICA`. Quem é atacado reage contra ele.
- **DANO**: o dano do golpe (um dado negativo, como `-1d4`, cura e não tem ACERTO).

Na batalha, a lista de dados mostra cada ataque assim: `soco  🎯 1d20+2 → 💥 1d6+2` (já com os seus atributos e pesquisas). Ao atacar, o app rola **primeiro o ACERTO e depois o DANO**, e mostra os dois nessa ordem (no app, no pedido ao GM e no canal de batalha do Discord). Os botões VIGOR / TÉCNICA / MENTE / NÚCLEO mostram o dado de verdade, com os bônus de pesquisa (ex.: `TÉCNICA (4d20+2)`).

---

## 6. Batalha

A batalha acontece num mapa quadriculado. A página **BATTLE** aparece sozinha quando o GM inicia uma batalha na sua operação. Mesmo minimizado, o app avisa quando chega **a sua vez**.

### Início: iniciativa
Quando o GM aperta START BATTLE, cada jogador rola **1d20** de iniciativa. Para rolar, aperte **🎲 ROLL INITIATIVE** no app ou digite `!iniciativa` no Discord. A batalha começa quando todos rolarem. O GM pode rolar por quem estiver ausente.

### No seu turno
- **Mover:** arraste o seu pino. Cada bloco andado sai do seu movimento do turno.
  - Na diagonal os passos alternam 1 e 2 blocos (1º = 1, 2º = 2, 3º = 1...). Andar na diagonal nunca rende mais que andar reto.
  - **Água** custa 2 blocos por passo.
  - **Paredes** e pinos do lado inimigo não deixam passar.
  - Não dá para passar espremido na diagonal entre duas paredes, nem parar em cima de outro pino.
- **Rolar atributos:** botões VIGOR / TÉCNICA / MENTE / NÚCLEO.
- **Atacar:** escolha o dado custom e aperte **🎯 AIM**.
  - Os blocos válidos ficam marcados no mapa. Aponte o mouse para ver quem seria atingido e clique para atacar.
  - **Esc** cancela.
- **Ajustar VIDA/FV:** use os botões −5 / −1 / +1 / +5 da sua ficha. Todo clique conta.
- **Condições** (atordoado, sangrando...): se a sua tiver teste de resistência, aparece o botão **SAVE** durante o seu turno.

### Fora do seu turno
Você só age **no seu turno**. Se mover ou agir fora dele, isso vira um **pedido ao GM**, que aceita ou recusa.

### ✨ USAR PERK
As pesquisas situacionais ("1x por batalha", "como ação", "contra o ambiente"...) você usa pelo botão **✨ USAR PERK** no seu painel da batalha, a qualquer momento da batalha (muitas são reações).
- Escolha a pesquisa e escreva como/em quem usa (ex.: "rerrolando meu teste de TÉCNICA").
- Vira um **pedido ao GM**, que aprova ou recusa. Aprovado, aparece no log e no canal de batalha do Discord; o efeito é aplicado pelo GM.
- As de **1x por batalha** voltam numa batalha nova; **1x por operação** só na próxima operação. As já usadas aparecem apagadas.
- Só valem as pesquisas da sua **conta ligada ao Discord**, no pino da sua **ficha principal (★)**.
- No Discord: `!perk` mostra as suas pesquisas desenhadas como a árvore do app (✅ automática, ✨ você usa, 🤝 combinada com o GM, ⬜ pode pesquisar). Na batalha vem um menu ✨: escolha a perk, escreva como/em quem e o pedido vai para o GM. Atalho: `!perk seleção | rerrolando meu teste`.

### Dano
O dano que **jogadores** rolam fica esperando o GM **ACEITAR** ou **RECUSAR** antes de valer. O GM passa os turnos com NEXT TURN.

### Reações: esquiva, bloqueio, contra-ataque
Todo ataque rola o **ACERTO** e o **DANO**. Quem é atacado pode **reagir uma vez por rodada** (volta no começo do seu turno):

| Reação | Valor | Deu certo (valor ≥ ACERTO) | Falhou |
|---|---|---|---|
| 💨 **ESQUIVA** | 8 + TÉCNICA, **+5 se o teste de VIGOR der 15+** | não leva dano | leva tudo |
| 🛡️ **BLOQUEIO** | 8 + VIGOR, **+5 se o teste de TÉCNICA der 15+** | dano ÷ 2 − VIGOR (mínimo 0) | dano − (1 + VIGOR ÷ 2) (mínimo 1) |
| 🔁 **CONTRA-ATAQUE** | 8 + (VIGOR + TÉCNICA) ÷ 2 | leva o golpe **e revida** com um dado seu | só leva o golpe |
| 😶 nenhuma | — | — | leva tudo (a reação fica guardada) |

- O **teste** é o dado do próprio atributo (o mesmo do botão VIGOR / TÉCNICA da ficha). **Empate é de quem defende.**
- Quando te atacam, aparece o quadro **⚔ REACT!** no app (com o ACERTO; o dano fica escondido) e uma menção no canal de batalha do Discord. Responda no app ou com `!reagir`.
- **Atacante escondido**: não dá para reagir.
- **Flanqueado** (dois inimigos em lados opostos, colados em você): antes de reagir, um teste de TÉCNICA ≥ 10 + a TÉCNICA do melhor flanqueador. Falhou: perde a reação.
- **Jogador contra jogador** funciona igual. O dano de um jogador continua esperando o GM aceitar, já com a reação aplicada.
- O GM reage pelos inimigos e aliados (na hora de aceitar o seu ataque). Inimigo **sem ficha** ataca pelo quadro **⚔ NPC ATTACK** do GM: ele digita o ACERTO e o DANO.
- Se você demorar, o GM pode aceitar sem esperar: conta como **sem reação**.
- Pesquisas ajudam: Reflexos Aprimorados (+1 ESQUIVA), Aprimoramento Estrutural (+3 BLOQUEIO), Anatomia Sobre-Humana (+1 BLOQUEIO e o bloqueio que falha reduz 1 a mais), Expressão Adaptativa (+2 nas duas), Consciência Multidirecional (flanqueado não perde a reação).
- Pesquisas de reação:
  - **Processamento Acelerado**: uma **2ª reação** na mesma rodada, que custa **2 FV**.
  - **Consciência Total**: você reage até a atacantes **escondidos**.
  - **Reação Instintiva** (1x por batalha): marque ⚡ no quadro REACT! (ou `!reagir esquiva instintiva`). A esquiva ou o bloqueio **dá certo sem rolar**; a esquiva te leva 1 bloco para longe do atacante, o bloqueio empurra o atacante 1 bloco (quem tem Densidade Corporal não é empurrado).
  - **Cálculo Instantâneo** (1x por batalha): marque 🧮 (ou `!reagir bloqueio calculo`) e a reação ganha **+3**.

### Regras automáticas
- **FV regenera** no começo de cada turno seu: 1d2 + metade do NÚCLEO (arredondado para baixo), até o máximo. O GM pode desligar isso.
- **Condições** contam uma rodada por vez e somem sozinhas. Algumas dão dano ou curam no começo do seu turno.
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
  - **AUTOMATIC**: o app aplica sozinho na sua ficha principal (★): VIDA, FV, movimento, pontos de poder, bônus e dados extras nos testes dos atributos, iniciativa, FV por turno, cura no fim da batalha, bônus contra condições. O ponto de poder de Estabilidade Mutacional / Expansão de Manifestação entra na hora.
  - **AUTOMATIC IN BATTLE (COMING)**: efeitos de batalha (esquiva, bloqueio, dano de poder, redução de dano...) que chegam com as reações. Até lá, o GM aplica.
  - **ASK THE GM WHEN YOU USE IT**: situacionais ("1x por batalha", "como ação"): na batalha você pede ao GM.
  - **DECIDED WITH THE GM**: você combina com o GM uma vez.
  - Os bônus seguem a sua **conta ligada ao Discord** e ficam na ficha principal: trocar a ★ leva os bônus junto.
  - **Aprimoramento Hereditário** pergunta qual atributo ganha o dado extra nos testes.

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

---

## 8. Recursos, Dados e Arsenal

Página **RESOURCES**. Você tem dois saldos:

- **RECURSOS** e **DADOS** — vêm de recompensas de missão e de ajustes do GM. O extrato registra cada entrada e saída.

### Arsenal
- Itens têm **nível (I–V)**, categoria (UTILIDADES, COMBATE, CONTROLE) e preço em Recursos e/ou Dados.
- Cada nível exige uma **graduação de crédito** mínima:
  RECRUTA < AGENTE < AGENTE ESPECIAL < AGENTE CHEFE < ESPECIALISTA < SUPERINTENDENTE.
- Sua graduação também limita **quantos itens de cada nível** você pode carregar.
- **ACQUIRE** compra o item. **Remover** um item do equipamento **não devolve** o preço.
- **Durabilidade:** alguns itens duram N operações. Cada operação de que você participa gasta 1. No zero, uma cópia quebra e você recebe uma notificação.
- **Equipamento padrão:**
  - **SAVE** guarda o equipamento atual como padrão.
  - **APPLY** recompra o que estiver faltando do padrão, cobrando normalmente.
  - Itens que o GM desativou, ou que a sua graduação não permite mais, ficam de fora.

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
- **Discord:** **LINK DISCORD** liga sua conta do Discord (veja a [seção 5](#5-fichas-personagem)).

Tudo fica salvo no seu PC.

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
| `!ficha criar <nome> <vigor> <tecnica> <mente> <nucleo>` | Cria uma ficha. Atributos de 0 até o limite do GM (4 no começo). |
| `!ficha set <nome>` | Define a ficha principal. |
| `!ficha editar <nome> <atributo> <valor>` | Muda um atributo. Só o dono ou um admin. |
| `!ficha deletar <nome>` | Apaga a ficha. Só o dono ou um admin. |
| `!ficha <nome>` / `!fichas [@usuário]` | Mostra uma ficha ou lista fichas. |
| `!poder <nome> <emissor> <intensificador> <manipulador> <acumulador>` | Distribui os pontos de poder (até 10, no máximo 3 em cada). |
| `!equipamentos <nome> <slot> <item>` | Equipa um item. Use `remover` para tirar. |
| `!stats [nome]` | Painel com botões de VIDA/FV e rolagens. Atualiza sozinho quando a ficha muda no app. |
| `!movimento [nome] [blocos]` | Vê o movimento. Só o GM muda (vira um bônus em cima de 3 + (VIGOR + TÉCNICA) ÷ 2). |

Nomes de ficha que só diferem em maiúsculas/minúsculas contam como **o mesmo nome**.

### Dados
| Comando | O que faz |
|---|---|
| `!dados` / `!dados ver <ficha>` | Mostra os dados da ficha. |
| `!dados add <ficha> <nome> <rolagem>` | Cria um dado custom (ex.: `2d6+1`, `1d2+VIGOR`). |
| `!dados remove <ficha> <nome>` | Remove um dado custom. |
| `!dados modo <ficha> <dado> <quantitativo\|qualitativo>` | Troca o modo de rolagem. |
| `!dados roll [ficha] <atributo\|dado>` | Rola um dado. Um dado de ataque rola o ACERTO primeiro e depois o DANO. |
| `!dados ataque <ficha> <dado> <alcance\|off>` | Põe ou tira o alcance de ataque. Os ataques completos (área, cone, corrente...) são configurados na página FICHAS do app. |
| `!dados acerto <ficha> <dado> <fórmula>` | O dado para ACERTAR esse ataque (padrão `1d20`; ex.: `1d20+VIGOR`). |
| `!dados tipo <ficha> <dado> <fisico\|arma\|poder>` | O tipo do ataque (as pesquisas de poder e de armas usam). |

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

**Apareceu "ALREADY RUNNING".**
Você clicou duas vezes na mesma coisa. O app ignorou a repetição para não fazer a ação duas vezes.
