"""The research texts as 10.15 shipped them, for the nodes 10.16 changed (frozen
for migration 37: a node still showing exactly these was never edited by the
GM, so it gets the new text). Never change this file."""

TEXTS_10_15 = {
    'bsh_anatomia': ('Anatomia Sobre-Humana', '+1 em testes de BLOQUEIO. Quando um bloqueio falha, você ainda reduz 1 do dano recebido.'),
    'bio_osseo': ('Reforço Ósseo', '1x por batalha, depois de saber o dano que vai receber (já contando bloqueio e reduções), anula até 3 × VIGOR desse dano.'),
    'bsh_supressao': ('Supressão de Características Negativas', '1x por batalha, escolha UMA opção: (a) Condição: fica imune a uma condição à sua escolha por 2 rodadas. (b) Ataque: escolha um ataque específico de um inimigo (uma arma, ou uma das formas de ataque de um poder); até o fim da batalha, o dano desse ataque em você cai pela metade. Não soma com Pele de Aço no mesmo golpe.'),
    'bsh_resistencia': ('Pele de Aço', '1x por batalha, depois do bloqueio (dando certo ou não), o dano final recebido cai pela metade.'),
    'cel_continua': ('Aura de Regeneração', 'Aliados a até 2 blocos recuperam 1 + metade da MENTE de VIDA (mínimo 1) no início do turno deles. Quando você cura um aliado, também recupera metade desse valor.'),
    'cel_ambiental': ('Contágio', 'O seu ENVENENADO dura +1 rodada e causa +2 de dano por turno.'),
    'neu_multidirecional': ('Leitura de Campo', 'Você não pode ser flanqueado. 1x por batalha, marca um inimigo que você vê: até o fim da batalha, você e seus aliados têm +2 no ACERTO contra ele, e ele não ganha bônus de cobertura.'),
}
