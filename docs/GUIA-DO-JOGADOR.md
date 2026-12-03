# LSH DATA BANK — Guia do Jogador

Versão 11.0.11 · Sistema **Motus Ultimatum**. Este guia é para quem joga. Instruções técnicas (build, banco, servidor) estão em [README-DEV.md](../README-DEV.md). Apresentação curta: [README](../README.md).
Na dúvida sobre uma regra, o Mestre (GM) decide.

## Sumário

1. [Instalar e entrar](#1-instalar-e-entrar)
2. [Tela principal](#2-tela-principal)
3. [Operações e BP](#3-operações-e-bp)
4. [Mapa de Operações](#4-mapa-de-operações)
5. [Fichas](#5-fichas)
6. [Batalha](#6-batalha)
7. [Pesquisa](#7-pesquisa)
8. [Recursos, Dados e Arsenal](#8-recursos-dados-e-arsenal)
9. [Mensagens e esquadrões](#9-mensagens-e-esquadrões)
10. [Notificações, documentos e preferências](#10-notificações-documentos-e-preferências)
11. [Console](#11-console)
12. [Bot do Discord](#12-bot-do-discord)
13. [Dúvidas comuns](#13-dúvidas-comuns)

---

## 1. Instalar e entrar

1. Rode o **LSH-Setup.exe** que o GM mandou. Para atualizar, rode o Setup novo por cima. Quando o GM publica uma versão nova, aparece o botão **UPDATE** no canto inferior direito: ele baixa, confere e instala sozinho.
2. O banco fica no PC do GM. Você precisa do **Tailscale** ligado e aprovado na rede do grupo.
3. Na tela de login, **CHOOSE DATABASE** mostra os jogos salvos (o nosso aparece como **LSH (Tailscale)**). **SET AS STANDARD** escolhe o que abre sempre que o app inicia. **ADVANCED CONNECTION...** serve para digitar os dados de conexão à mão.
4. Entre com o usuário e a senha que o GM criou. A senha do banco fica no Gerenciador de Credenciais do Windows.

- **NO CONTACT** ou **DATABASE ERROR**: o app não alcançou o banco. Confira o Tailscale e digite `DATABASE CONNECT` no console. A mensagem diz em que etapa falhou.
- **DATABASE UPDATE NEEDED**: o GM precisa entrar primeiro com a versão nova para atualizar o banco.
- **CHOOSE DATABASE**: escolhe o jogo. **SET AS STANDARD** abre sempre o mesmo; **FORGET** só tira da lista; **DELETE** (só em jogos hospedados neste PC) apaga o jogo de vez, com cópia de segurança.

**Outros grupos** podem usar o LSH com o próprio servidor: **CREATE DATABASE** cria um jogo no PC de quem clica (só este PC, mesma rede ou VPN) e gera um **código de convite** (`LSH1-...`); quem recebe usa **JOIN WITH INVITE CODE**. O código contém a senha do banco: não repasse.

## 2. Tela principal

O menu à esquerda mostra só as páginas que você pode usar:

| Página | Para que serve |
|---|---|
| OVERVIEW | Resumo, notificações não lidas, console |
| OPERATIONS | A operação ativa: participar, sair, histórico |
| OPERATIONS MAP | Territórios: reconhecimento, conquista, defesa, extração |
| BATTLE | Aparece só enquanto o GM roda uma batalha na sua operação |
| FICHAS | Suas fichas (as mesmas do bot do Discord) |
| RESEARCH | Sua árvore de pesquisa, paga com DADOS |
| MESSENGER | Mensagens diretas, grupos e esquadrões |
| DOCUMENTS | Arquivo de documentos do LSH |
| RESOURCES | Recursos, Dados, Arsenal e storage |
| NOTIFICATIONS | Avisos do sistema |
| PREFERENCES | Visual, foto de perfil e ligação com o Discord |

ADMINISTRATION aparece para credencial 4 ou mais. A barra de baixo mostra o que o app está fazendo; um pedido feito durante outro entra na fila.

## 3. Operações e BP

- Uma **operação** é uma sessão de jogo; só uma fica ativa, e o GM abre e fecha.
- Ao abrir, cada presente recebe **1 BP** para gastar no mapa. O BP não gasto some quando a operação fecha.
- Atrasado: **REQUEST TO JOIN** (o GM aprova). **LEAVE** sai, sem volta nessa operação.
- Ao fechar: itens com duração se desgastam e uma batalha aberta termina.

## 4. Mapa de Operações

Donos dos lotes: **LSH** (nosso), **NEUTRO**, **GOVERNO** e **ORGANIZAÇÃO INIMIGA** (esses dois escondidos até o reconhecimento). Roda do mouse = zoom, arrastar = mover, passar o mouse = dono e missão. Clique no lote, escolha a ação e aperte **PERFORM ACTION**.

| Ação | Efeito | Custo |
|---|---|---|
| QUEUE MANUAL RECON | Investiga uma missão; ela aparece na próxima operação (1x por operação) | 1 BP |
| RECON GOVERNMENT / ENEMY ORG | Revela todos os lotes daquela facção nesta operação | 1 BP |
| CONQUER | Conquista um lote com missão concluída | 1 BP |
| DEFEND | Defende um lote do LSH na fronteira | 1 BP |
| EXTRACT | Extrai recursos de um lote conquistado | 1 BP |

- Só lotes vizinhos do território do LSH, e só quem está presente.
- A missão AUTO é sorteada de graça ao abrir a operação. Só o GM marca uma missão como concluída; os presentes recebem a recompensa.
- Missões não resolvidas podem mudar de lugar na operação seguinte, com risco crescente.

## 5. Fichas

As fichas são as mesmas no app (FICHAS) e no Discord (`!ficha`).

**Ligar o Discord** (uma vez): PREFERENCES > **LINK DISCORD** mostra um código; no Discord digite `!vincular CÓDIGO`. O código vale uma vez, por 10 minutos. **UNLINK** desfaz.

**Mudanças são pedidos ao GM.** Mudar atributos, poderes ou dados custom, criar ou apagar uma ficha: faça a mudança e aperte **SEND TO THE GM**. A ficha só muda quando o GM aceita (você é notificado). **TAKE BACK** desiste; **MY REQUESTS** mostra o histórico. Sem pedido: VIDA/FV fora da batalha, a ficha principal (★), a imagem do pino e o inventário.

### Números da ficha

- **Atributos** VIGOR, TÉCNICA, MENTE e NÚCLEO, de 0 até o limite do GM (começa em 4). Só o GM sobe atributos. O dado de cada um é **(atributo + 1)d20**.
- **VIDA** máx. = 10 + 10 × VIGOR. **FV** máx. = 10 + 10 × MENTE. Podem passar do máximo; mínimo 0.
- **Movimento** = 3 + (VIGOR + TÉCNICA) ÷ 2 blocos por turno (para baixo).
- **Poderes** (Emissor, Intensificador, Manipulador, Acumulador): cada subida de NÚCLEO dá pontos; baixar nunca tira. Máximo 10 pontos, 3 por poder.
- **WHY THESE NUMBERS** explica cada número (base + pesquisas + itens + condições).
- As pesquisas só valem na **ficha principal (★)**.

### Dados custom e ataques

- Fórmulas como `1d8+2`, `2d6-1d4`, `1d2+VIGOR`, `NÚCLEOd4`, `1d6+MENTE/2` (abreviações `VIG`, `TÉC`, `MEN`, `NÚC`). Modo **quantitativo** soma tudo; **qualitativo** fica com o melhor dado. Dado negativo cura.
- **Custo** pago ao usar na batalha: FV (`3`, `1d4`, `1+MENTE/2`) ou partes nomeadas (`2d3 VIDA, 1d3 FV`). Um custo de VIDA nunca te derruba: o app recusa.
- Cada dado tem **TIPO** (FÍSICO, ARMA, PODER), **ACERTO** (padrão `1d20`; soco `1d20+VIGOR`, poder `1d20+NÚCLEO`, arma `1d20+TÉCNICA`), **DANO** e **ON HIT** (condição deixada no alvo, ex.: `ENVENENADO 2`).
- **Forma de ataque** (botão de ataque do dado):

| Tipo | O que é |
|---|---|
| projétil | tiro até um bloco; para no primeiro que encontra |
| linha | feixe ou onda na direção do mouse; acerta todos no caminho |
| cone | abre a partir de você |
| área | cai num bloco e acerta a forma em volta |
| corrente | acerta alguém e salta para os mais próximos |
| colocação | zona, armadilha ou barreira no chão por algumas rodadas |

  Opções: alcance, largura, trajetória (reta precisa de visão; arco passa por cima), colisão, área do impacto, quem afeta, e **HITS YOU** (nunca, dentro da área, ou sempre).

### Inventário

- Itens vêm do GM (loot) ou do Arsenal. **EQUIP / TAKE OFF**: um item por lugar, até 2 apetrechos. Só se equipa o que a ficha tem.
- Item equipado vale na hora: armas aparecem entre os seus dados; bônus de VIDA, FV, movimento, ACERTO e **resistência** (física, arma, poder).
- **USE** gasta um consumível. **GIVE TO RESEARCH** troca o item pelos Recursos/Dados dele. **LOAD** escolhe a carga de itens com cargas.
- Alguns itens têm **usos** e **duração** em operações (coluna STATE). No zero, o item some.
- **PIN PICTURE** escolhe a imagem do seu pino no mapa (ícone ou foto).

## 6. Batalha

Mapa quadriculado. A página BATTLE aparece quando o GM inicia uma batalha na sua operação; o app avisa quando é a sua vez, mesmo minimizado.

- **Iniciativa**: 1d20, com **ROLL INITIATIVE** ou `!iniciativa`. Começa quando todos rolarem.
- **TURN ORDER** flutua sobre o mapa: rodada, iniciativa, estado (OK, HURT, DOWN) e condições de cada pino. **LOG** mostra tudo o que aconteceu. Dois cliques num pino abrem os detalhes.

### No seu turno

Você tem **1 ação de movimento**, **1 ação padrão** e ações livres.

- **Movimento**: arraste o pino; dá para dividir (andar, atacar, andar). Diagonal alterna 1 e 2 blocos. Água e terreno difícil custam 2 por passo. Paredes, portas fechadas e inimigos bloqueiam; meia cobertura não.
- **Ação padrão**: um ataque (escolha o dado e clique no alvo), uma perk "como ação", ou **CORRER** (andar todos os blocos de novo).
- **Ações livres**: reações, testes de atributo, ligar a AURA, REFORÇO ÓSSEO e perks que só mudam algo.
- **Soco**: toda ficha tem, só em alvo colado. ACERTO `1d20 + TÉCNICA`, DANO `1d4 + VIGOR ÷ 2`, mais metade do menor entre VIGOR e TÉCNICA.
- Atacar um bloco vazio gasta a ação: se havia alguém escondido, ele é atingido.
- **AIM** mira de novo com o mesmo dado; Esc ou botão direito cancela.
- Fora do seu turno, mover ou agir vira pedido ao GM. O GM pode recusar um ataque (a ação volta).
- Botão direito num pino: **follows** (seguir) e **carries** (carregar nas costas ou no colo; pesa 4 − VIGOR ou 5 − VIGOR blocos, mínimo 1).

### Reações

1. O atacante rola o ACERTO. 2. O atacado escolhe a reação sem ver o número. 3. O DANO só é rolado se acertou. 4. Saem do dano o bloqueio, as pesquisas e a resistência dos itens; um golpe que acertou dá pelo menos 1.

Uma reação por rodada (volta no começo do seu turno). Empate é de quem defende.

| Reação | Valor | Deu certo | Falhou |
|---|---|---|---|
| ESQUIVA | 8 + TÉCNICA (+5 se o teste de VIGOR der 15+) | sem dano | leva tudo |
| BLOQUEIO | 8 + VIGOR (+5 se o teste de TÉCNICA der 15+) | dano ÷ 2 − VIGOR (mín. 0) | dano − (1 + VIGOR ÷ 2) (mín. 1) |
| CONTRA-ATAQUE | 8 + (VIGOR + TÉCNICA) ÷ 2 | leva o golpe e revida | só leva o golpe |
| nenhuma | — | — | leva tudo (reação guardada) |

- Responda no quadro **REACT!** do app ou com `!reagir`.
- Atacante escondido: sem reação. **Flanqueado** (dois inimigos colados em lados opostos): teste de TÉCNICA ≥ 10 + TÉCNICA do melhor flanqueador, ou perde a reação.
- **Meia cobertura** entre você e um ataque reto: o atacante rola o ACERTO duas vezes e fica com o pior.
- Dano rolado por jogadores espera o GM aceitar.

### Perks na batalha

**USAR PERK** no seu painel lista as suas pesquisas de batalha. Quase todas o app aplica na hora (escolha em quem/qual e clique **USE IT**). As de +3 num teste o GM aprova; as de reação ficam no quadro REACT!. **AURA** e **REFORÇO ÓSSEO** têm botões próprios. As de 1x por batalha voltam numa batalha nova; quem está com 0 VIDA não usa perks.

### Regras automáticas

- FV regenera no começo do seu turno: 1d2 + NÚCLEO ÷ 2.
- Condições contam uma rodada por vez; ENVENENADO tira 2 VIDA por turno.
- A VIDA dos inimigos aparece só como INTACTO, FERIDO ou DERROTADO. Névoa cobre partes do mapa até o GM revelar.
- Pinos com ficha usam a VIDA da ficha (a mesma do `!stats`). Eventos importantes vão para o canal de batalha do Discord.

## 7. Pesquisa

Cada jogador tem a própria árvore, paga com **DADOS**. São 5 árvores (Bioengenharia Experimental, Evolução e Manifestação de Poderes, Biologia Sobre-Humana, Neurobiologia e Consciência, Engenharia Celular), cada uma com raiz (I), 2 ramos (II), 4 especializações (III) e 8 finais (IV).

- Precisa ter a pesquisa anterior. Fica pronta na hora.
- Custo padrão: I = 1, II = 2, III = 3, IV = 4 DADOS. As finais também custam **1 ponto de atributo** da ficha principal (ex.: `4 DATA + 1 VIG`).
- Cada pesquisa diz como funciona: automática, usada em USAR PERK, aprovada pelo GM, usada numa reação ou com botão próprio.
- Os bônus seguem a sua conta ligada ao Discord e ficam na ficha principal (★).
- Na tela: hexágono aceso = pesquisado, pulsando = pronto, preço em vermelho = falta DADOS ou atributo, cadeado = falta a anterior. Duplo clique ou **UNLOCK NOW** pesquisa.

## 8. Recursos, Dados e Arsenal

Página RESOURCES: saldos de **RECURSOS** (laranja, `R`) e **DADOS** (azul, `D`), com extrato.

- Itens do Arsenal têm nível (I a V), categoria, tipo e preço. Cada nível exige uma graduação de crédito (RECRUTA < AGENTE < AGENTE ESPECIAL < AGENTE CHEFE < ESPECIALISTA < SUPERINTENDENTE), que também limita quantos itens de cada nível você carrega.
- **Carrinho**: **ADD** e **−/+** montam o loadout de graça; **BUY** paga e põe tudo no inventário da ficha escolhida (ou no storage). **SAVE THE CART AS MY STANDARD LOADOUT** guarda o padrão; **PUT MY STANDARD LOADOUT IN THE CART** repõe o que falta.
- **STORAGE**: **MY STORAGE** é só seu e não gasta duração; **SHARED STORAGE** é de todos. Não dá para guardar nem pegar durante uma batalha.

## 9. Mensagens e esquadrões

- **NEW MESSAGE** (direta) e **NEW GROUP**. Quem criou o grupo pode apagá-lo; qualquer um sai com **LEAVE GROUP / SQUAD**.
- Até 4 anexos de 8 MB por mensagem. Programas não abrem direto, só são salvos.
- Reações nas mensagens, quem está digitando, quem está online e não lidas. Mensagens com mais de 30 dias são apagadas.
- **Esquadrões**: credencial 4+ cria e escolhe o líder; cada um tem chat próprio; entrada por **REQUEST TO JOIN**.

## 10. Notificações, documentos e preferências

- **NOTIFICATIONS**: avisos agrupados por dia; **UNREAD** filtra, **MARK ALL READ** marca tudo, o botão de cada aviso abre a página certa.
- **DOCUMENTS**: cada documento tem credencial (1–5) e divisão; você vê e edita só o que elas permitem. **NEW FROM TEMPLATE** usa um modelo. Apagados vão para a lixeira (o GM restaura; somem após 15 dias).
- **PREFERENCES**: foto de perfil (ajuste o recorte antes de salvar; as 12 últimas ficam guardadas), tema visual, efeito de TV antiga (CRT), roda do mouse e animações do mapa de batalha, rolagem suave, aviso de mensagem nova e LINK DISCORD. Tudo fica no seu PC, menos a foto.

## 11. Console

Na aba principal. `HELP` lista tudo; ↑ e ↓ trazem comandos anteriores.

| Comando | O que faz |
|---|---|
| `OPEN <página>` | Abre uma página (MAP, DOCUMENTS, OPERATIONS, MESSAGES, RESOURCES, BATTLE, FICHAS, RESEARCH...) |
| `LIST` / `SEARCH <texto>` / `READ <id ou título>` | Lista, busca e lê documentos |
| `ADD` / `EDIT <id>` / `DELETE <id>` | Cria, edita e apaga documentos |
| `WHOAMI` / `STATUS` / `VERSION` | Conta, conexão e versão |
| `THEME <nome>` / `CRT ON` / `CRT OFF` | Visual |
| `DATABASE CONNECT` | Testa a conexão com o banco |
| `CLEAR` / `LOGOUT` / `EXIT` | Limpa, sai da conta, fecha |

## 12. Bot do Discord

`!comandos` lista tudo. Comandos que mudam a ficha viram pedido ao GM.

| Comando | O que faz |
|---|---|
| `!ficha` / `!ficha <nome>` / `!fichas [@usuário]` | Mostra fichas |
| `!ficha criar <nome> <vigor> <tecnica> <mente> <nucleo>` | Pede uma ficha nova |
| `!ficha set <nome>` | Define a ficha principal |
| `!ficha editar <nome> <atributo> <valor>` / `!ficha deletar <nome>` | Pede mudança ou exclusão |
| `!poder <nome> <emissor> <intensificador> <manipulador> <acumulador>` | Pede a distribuição dos pontos de poder |
| `!stats [nome]` | Painel de VIDA/FV e rolagens |
| `!movimento [nome]` | Mostra o movimento |
| `!dados` / `!dados add\|remove <ficha> <nome> [rolagem]` | Dados custom |
| `!dados roll [ficha] <atributo\|dado>` | Rola (ataques: ACERTO e depois DANO) |
| `!dados ataque\|acerto\|tipo\|condicao\|modo <ficha> <dado> ...` | Configura o dado (forma, ACERTO, tipo, ON HIT, modo) |
| `!batalha` | Estado da batalha |
| `!iniciativa` | Rola iniciativa |
| `!reagir <esquiva\|bloqueio\|nada>` / `!reagir contra <dado>` / `!reagir pele` | Reage a um ataque |
| `!perk` / `!perk <nome> \| <detalhes>` | Pesquisas e uso de perks |
| `!aura [on\|off]` / `!osseo` | Aura de Regeneração / Reforço Ósseo |
| `!vincular <código>` | Liga o Discord ao app |
| `!sb` | Soundboard (`!sb help` explica) |
| `!ping` / `!limpar` | Testa o bot / limpa as mensagens dele |

## 13. Dúvidas comuns

- **A página BATTLE sumiu.** Ela só aparece enquanto o GM roda uma batalha na sua operação.
- **Movi e nada aconteceu.** Não era o seu turno: virou pedido ao GM.
- **Meu dano não entrou.** Dano de jogador espera o GM aceitar.
- **Não consigo agir no mapa.** Confira presença na operação, BP e fronteira com o LSH; o botão explica o motivo.
- **Minha ficha do Discord não aparece.** Ligue o Discord em PREFERENCES > LINK DISCORD.
- **A pesquisa não mudou a ficha.** Os bônus vão para a ficha principal (★) da conta ligada ao Discord.
- **O chat ou a batalha pararam.** Voltam sozinhos em segundos; se não, confira o Tailscale.
- **ALREADY RUNNING.** Você clicou duas vezes; a repetição foi ignorada.

## Créditos

This work includes material taken from the System Reference Document 5.1 (“SRD 5.1”) by Wizards of the Coast LLC, available at https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 is licensed under the Creative Commons Attribution 4.0 International License (CC BY 4.0). Adapted and partly translated into Portuguese; structured data from 5e-bits/5e-database (MIT).
