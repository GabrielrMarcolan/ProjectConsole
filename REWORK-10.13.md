# 10.13 rework: attributes, reactions, research

Built from `order.txt` and the 75 notes in the Research Perk Review. Everything
here is a proposal you can veto; the checklist in `history/BugListing-1.0-to-10.14.txt` (section
"10.13 REWORK") tracks what is built. Perk texts are in Portuguese because
players read them.

## 1. Attributes

| | Rule |
|---|---|
| Limit | Every attribute goes from 0 to **LIMIT** (default **4**, changed by the GM in operation settings). Only the GM levels attributes up: no perk gives attribute points or raises a limit. |
| VIDA | 10 + 10 × VIGOR (as today: 10 to 50) |
| FV | 10 + 10 × MENTE (as today: 10 to 50) |
| MOVIMENTO | **3 + (VIGOR + TÉCNICA) ÷ 2**, rounded down: 0/0 = 3 blocks, 4/4 = 7. Research adds on top. It is no longer typed in the ficha. |
| Pontos de poder | Earned from NÚCLEO like experience: **every time NÚCLEO goes up** you earn the difference; NÚCLEO going down (research, GM) never removes them. Up to **10 points in total, 3 per power type**. |
| Attribute dice | (attribute + 1)d20, keep the best (as today) |

Why: with LIMIT 4 every build is between 10 and 50 VIDA/FV and 3–7 blocks, so a
single perk (+4 VIDA, +1 block) is visible but never decisive.

## 2. Research

* No more waiting for operations: every research is instant.
* Cost: tier I 1 DATA, II 2 DATA, III 3 DATA, **IV 4 DATA + 1 point of the
  perk's attribute** (the attribute goes down by 1).
* Why it is fair: a character at the LIMIT can't grow an attribute anymore, so a
  capstone turns the next attribute award into a permanent perk; a newer
  character chooses between a stronger attribute now and a perk.
* Two kinds of perk:
  * **AUTO**: the app applies it (VIDA, FV, MOVIMENTO, initiative, test bonuses,
    damage reduction, end-of-battle healing, fog vision).
  * **PEDIDO**: situational ("1x por batalha", "quando..."): in battle the player
    presses **USAR PERK** and the GM approves or denies it, like out-of-turn
    requests. (order.txt: "subjective perks ... a request to the DM".)

## 3. Reactions: dodge, block, counterattack (your 2nd version) — DONE in step 8

Every attack (a custom die with ATTACK) has **two formulas** the player or GM
writes, with attribute names allowed:

* **ACERTO** (hit): what the attacker rolls, e.g. `1d20+VIGOR` for a punch,
  `1d20+NÚCLEO` for a power, `1d20+TÉCNICA` for a gun. Default `1d20`.
* **DANO** (damage): the die it already has, e.g. `1d6+VIGOR`.

The attacked player (or the GM for an NPC) picks ONE reaction per round:

| Reaction | Defence value | Wins (value ≥ ACERTO) | Loses |
|---|---|---|---|
| **ESQUIVA** | 8 + TÉCNICA + **5 if a VIGOR test ≥ 15** | no damage | full damage |
| **BLOQUEIO** | 8 + VIGOR + **5 if a TÉCNICA test ≥ 15** | damage ÷ 2 − VIGOR (min 0) | damage − (1 + VIGOR ÷ 2) (min 1) |
| **CONTRA-ATAQUE** | 8 + (VIGOR + TÉCNICA) ÷ 2 | the attacker missed it: you take the hit, then strike back with one of your attacks' DANO | you just take the hit |
| none | — | — | full damage |

* "Test" = the attribute's own dice, (attribute + 1)d20 keeping the best.
* Ties go to the defender. Research adds to the values (ESQUIVA +1/+2,
  BLOQUEIO +1/+3) and to the attacker's ACERTO (power / ranged perks).
* Odds with an attacker rolling 1d20 + A against a defender with A in both:

| A | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| dodge / block works | 48% | 53% | 56% | 59% | 61% |
| attacker 2 stronger | 38% | 43% | 46% | 49% | 51% |
| defender 2 stronger | 66% | 69% | 71% | 72% | 73% |
| counter lands | 40% | 40% | 40% | 40% | 40% |

* One reaction per round per pin (resets on its own turn).
* A hidden attacker can't be reacted to (unless Consciência Total).
* Flanked (two enemies adjacent on opposite sides): TÉCNICA test ≥ 10 +
  the highest flanker's TÉCNICA to keep the reaction (Consciência
  Multidirecional skips it).
* Player vs player works the same: both sides are fichas.

## 4. The 75 perks

Tier IV cost shows the attribute paid. Every name/text below replaces the
current one (keys stay, so research already done is kept).

### Bioengenharia Experimental (corpo, VIDA) — capstones pay VIGOR

| Key | T | Name | Perk | Kind |
|---|---|---|---|---|
| bio | I | Bioengenharia Experimental | Libera a árvore. +4 VIDA máxima. | AUTO |
| bio_cadeira | II | Cadeira de Melhorias | +6 VIDA máxima. | AUTO |
| bio_estrutural | III | Aprimoramento Estrutural | +3 em testes de VIGOR contra impactos, quedas e empurrões, e em BLOQUEIO. | AUTO |
| bio_muscular | IV | Fortalecimento Muscular | Cada ponto de VIGOR vale 13 de VIDA máxima (em vez de 10). | AUTO |
| bio_osseo | IV | Reforço Ósseo | O primeiro dano recebido em cada batalha é reduzido em 5. | AUTO |
| bio_otimizacao | III | Otimização Biológica | +1 MOVIMENTO. | AUTO |
| bio_metabolismo | IV | Metabolismo Otimizado | +5 FV máxima e +1 FV recuperada em cada turno seu. | AUTO |
| bio_eficiencia | IV | Eficiência Regenerativa | Ao fim de cada batalha, recupera 2d4 + 2 × VIGOR de VIDA (substitui Recuperação Acelerada). | AUTO |
| bio_estabilizacao | II | Estabilização Pós-Procedimento | +5 FV máxima. | AUTO |
| bio_recuperacao | III | Recuperação Acelerada | Ao fim de cada batalha, recupera 1d4 + VIGOR de VIDA. | AUTO |
| bio_tecidos | IV | Regeneração de Tecidos | 1x por batalha, como ação: recupera 2d3 + VIGOR de VIDA e remove 1 condição. | PEDIDO |
| bio_cicatrizacao | IV | Cicatrização Profunda | 1x por batalha, ao cair a 0 VIDA, fica com 1 + VIGOR. | AUTO |
| bio_tolerancia | III | Tolerância Experimental | +2 em testes para resistir a condições (atordoado, envenenado...). | AUTO |
| bio_procedimentos | IV | Resistência a Procedimentos | Condições negativas em você duram 1 rodada a menos (mínimo 1) e +1 nos testes contra elas. | AUTO |
| bio_mutacional | IV | Estabilidade Mutacional | O máximo de pontos de poder sobe para 12 e você ganha 1 ponto de poder agora. | AUTO |

### Evolução e Manifestação de Poderes (NÚCLEO) — capstones pay NÚCLEO

"Bônus de ataque" means: **+N na DT** que o alvo precisa para esquivar/bloquear.

| Key | T | Name | Perk | Kind |
|---|---|---|---|---|
| pod | I | Evolução e Manifestação de Poderes | Libera a árvore. +5 FV máxima. | AUTO |
| pod_compreensao | II | Compreensão da Manifestação | +1 no ACERTO dos seus ataques com poderes. | AUTO |
| pod_controle | III | Controle Refinado | +2 de alcance em ataques de poder. | AUTO |
| pod_precisao | IV | Precisão Sobrenatural | +3 no ACERTO dos seus poderes (substitui o +1). | AUTO |
| pod_multi | IV | Multimanifestação | 1x por batalha, usa dois poderes no mesmo turno (paga a FV dos dois). | PEDIDO |
| pod_desperdicio | III | Redução de Desperdício | Poderes custam 1 FV a menos (mínimo 1). | AUTO |
| pod_eficiencia | IV | Eficiência de Poder | 1x por batalha, um poder não custa FV. | PEDIDO |
| pod_custo | IV | Redução de Custo | Poderes custam 2 FV a menos (mínimo 1; substitui o 1). | AUTO |
| pod_estimulo | II | Estímulo Evolutivo | +1 no dano de poderes. | AUTO |
| pod_amplificacao | III | Amplificação de Poder | +2 no dano de poderes (substitui o +1). | AUTO |
| pod_concentrada | IV | Potência Concentrada | Poderes contra um único alvo causam +1d4 + NÚCLEO de dano. | AUTO |
| pod_expandida | IV | Potência Expandida | Poderes em área ganham +1 de raio e +metade do NÚCLEO (mínimo 1) de dano. | AUTO |
| pod_expansao | III | Expansão de Manifestação | +1 ponto de poder, e o máximo por tipo de poder sobe para 4. | AUTO |
| pod_aplicacao | IV | Aprimoramento de Poder | Uma característica de um poder seu se expande (mais alcance, um alvo a mais ou um efeito novo), combinado com o mestre. | PEDIDO (1x, ao concluir) |
| pod_alternativa | IV | Intensidade | Escolha um poder: +2 de dano e +1 de alcance nele, para sempre. | AUTO |

### Biologia Sobre-Humana (adaptação, resistência) — capstones pay VIGOR

| Key | T | Name | Perk | Kind |
|---|---|---|---|---|
| bsh | I | Biologia Sobre-Humana | Libera a árvore. +3 VIDA e +2 FV máximas. | AUTO |
| bsh_anatomia | II | Anatomia Sobre-Humana | +1 em testes de BLOQUEIO; um bloqueio que falha reduz 1 a mais. | AUTO |
| bsh_reforco | III | Reforço Corporal | Todo dano físico recebido é reduzido em 1 (mínimo 1). | AUTO |
| bsh_resistencia | IV | Pele de Aço | 1x por batalha, um dano recebido cai pela metade. | PEDIDO |
| bsh_densidade | IV | Densidade Corporal | Dano físico recebido −2 (substitui o 1) e empurrões não te movem. | AUTO |
| bsh_adaptacao | III | Adaptação Orgânica | +3 em testes contra o ambiente (frio, calor, fome, cansaço). | AUTO |
| bsh_orgaos | IV | Órgãos Adaptados | Venenos e gases não te afetam por 1 + VIGOR rodadas por batalha; depois você sofre 1 de dano por rodada, +1 a cada rodada. | AUTO |
| bsh_ambiental | IV | Corpo Adaptável | Gaste 3 FV para adaptar o corpo por uma batalha (ver no escuro, respirar na água, pele térmica...). O mestre decide se a adaptação serve. | PEDIDO |
| bsh_genetica | II | Genética Sobre-Humana | +5 FV máxima. | AUTO |
| bsh_selecao | III | Seleção Genética | 1x por batalha, rerrola qualquer dado seu. | PEDIDO |
| bsh_hereditario | IV | Aprimoramento Hereditário | Escolha um atributo: os testes dele rolam 1 dado a mais ((atributo + 2)d20). Não muda VIDA, FV nem MOVIMENTO. | AUTO |
| bsh_supressao | IV | Supressão de Características Negativas | 1x por batalha, escolha uma origem de dano: uma condição (fica imune por 2 rodadas, depois como Órgãos Adaptados), um poder específico (−50% do dano) ou uma fonte específica (−4 por golpe). | PEDIDO |
| bsh_expressao | III | Expressão Genética | +2 em testes do seu atributo mais alto. | AUTO |
| bsh_potencial | IV | Ativação de Potencial | 1x por batalha, +5 em qualquer rolagem sua (inclusive dano), depois de ver o resultado. | PEDIDO |
| bsh_adaptativa | IV | Expressão Adaptativa | +2 em testes de ESQUIVA e BLOQUEIO e +1 MOVIMENTO. | AUTO |

### Neurobiologia e Consciência (percepção, reflexos) — capstones pay TÉCNICA or MENTE

| Key | T | Name | Perk | Kind |
|---|---|---|---|---|
| neu | I | Neurobiologia e Consciência | Libera a árvore. +5 FV máxima. | AUTO |
| neu_interface | II | Interface Neural | +2 em testes de TÉCNICA. | AUTO |
| neu_controle | III | Controle Neural | +1 de dano com armas e itens do Arsenal. | AUTO |
| neu_preciso | IV (TÉC) | Controle Preciso | Ataques à distância (armas e poderes): +2 no ACERTO e +1 de alcance. | AUTO |
| neu_simultaneo | IV (TÉC) | Controle Simultâneo | No mesmo turno pode usar 2 itens do Arsenal do mesmo tipo (2 armas, 2 de ajuda...). | PEDIDO |
| neu_reflexos | III | Reflexos Aprimorados | +2 na iniciativa e +1 em testes de ESQUIVA. | AUTO |
| neu_instintiva | IV (TÉC) | Reação Instintiva | 1x por batalha, sua esquiva ou bloqueio dá certo sem rolar: a esquiva te leva 1 bloco para longe do atacante; o bloqueio empurra o atacante 1 bloco. | PEDIDO |
| neu_instantanea | IV (TÉC) | Resposta Instantânea | Sempre age primeiro na rodada 1; depois segue a sua iniciativa normal (sem turno duplo). | AUTO |
| neu_expansao | II | Expansão Cognitiva | +2 em testes de MENTE. | AUTO |
| neu_processamento | III | Processamento Acelerado | Pode reagir 2 vezes por rodada; a segunda reação custa 2 FV. | AUTO |
| neu_percepcao | IV (MEN) | Consciência Total | Nunca é pego de surpresa: pode reagir até a atacantes escondidos. | AUTO |
| neu_calculo | IV (MEN) | Cálculo Instantâneo | +3 em testes de MENTE e TÉCNICA para resolver problemas, e 1x por batalha +3 numa reação. | PEDIDO |
| neu_consciencia | III | Percepção Ampliada | Enxerga 3 blocos mais longe na névoa de guerra (não revela inimigos escondidos). | AUTO |
| neu_ampliada | IV (MEN) | Olhos de Águia | Ataques à distância ganham +2 de alcance e você vê inimigos a até 2 blocos mesmo atrás de cobertura. | AUTO |
| neu_multidirecional | IV (MEN) | Consciência Multidirecional | Ser flanqueado não tira a sua reação. | AUTO |

### Engenharia Celular (suporte: curar, sustentar e contaminar) — capstones pay MENTE

You said this tree was too close to the others. It now does what no other tree
does: works on **other people's** cells (heal and save allies, poison enemies).

| Key | T | Name | Perk | Kind |
|---|---|---|---|---|
| cel | I | Engenharia Celular | Libera a árvore. Como ação, transfere até 5 da sua VIDA para um aliado adjacente. | PEDIDO |
| cel_regeneracao | II | Cura Dirigida | Suas curas em aliados curam +2. | AUTO |
| cel_cicatrizacao | III | Estabilizar | Como ação, um aliado adjacente com 0 VIDA volta com 1 + MENTE (1x por batalha por aliado). | PEDIDO |
| cel_profunda | IV | Pulso Regenerativo | 1x por batalha, você e aliados a até 2 blocos recuperam 1d6 + MENTE. | PEDIDO |
| cel_continua | IV | Aura de Regeneração | Aliados adjacentes a você recuperam 1 VIDA no início do turno deles. | AUTO |
| cel_tecidual | III | Doação de Fôlego | Como ação, gasta 2 FV e dá 1d4 + MENTE de FV a um aliado adjacente. | PEDIDO |
| cel_orgaos | IV | Simbiose | 1x por batalha, liga-se a um aliado até o fim da batalha: metade do dano que ele recebe vai para você. | PEDIDO |
| cel_estrutural | IV | Reconstrução | 1x por operação, um aliado derrotado nesta batalha volta com metade da VIDA. | PEDIDO |
| cel_adaptacao | II | Toxina Celular | Seus ataques corpo a corpo podem aplicar ENVENENADO por 1 rodada, gastando 1 FV. | PEDIDO |
| cel_ambiental | III | Contágio | O seu ENVENENADO dura 1 rodada a mais e causa +1 de dano por turno. | AUTO |
| cel_termica | IV | Necrose | Inimigos envenenados por você recebem +2 de dano de qualquer ataque. | AUTO |
| cel_atmosferica | IV | Nuvem de Esporos | 1x por batalha: área de raio 1 a até 4 blocos, todos ficam ENVENENADOS por 2 rodadas. | PEDIDO |
| cel_biologica | III | Purgar | Como ação, remove 1 condição de um aliado adjacente (ou de você). | PEDIDO |
| cel_toxinas | IV | Anticorpos | Você e aliados adjacentes têm +3 em testes contra condições. | AUTO |
| cel_patogenos | IV | Imunidade Compartilhada | 1x por batalha, um aliado fica imune a novas condições por 2 rodadas. | PEDIDO |

## 5. Map / combat layout editor (GM only)

A new GM-only tab, like a small design tool: a canvas with the grid, a tool
palette (walls, cover, water, hazard, pins, zones, background image, text
notes), layers, undo/redo, and templates you save and later load into a
battle session (or create one from it). Built last, after the rules above.
