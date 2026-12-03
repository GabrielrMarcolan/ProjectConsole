"""What each class gains by level and each race has (SRD 5.1 names, in
Portuguese), with the SRD's subclass. Pure data for creation and level up."""
from __future__ import annotations

ABILITY_LEVELS = {"guerreiro": (4, 6, 8, 12, 14, 16, 19), "ladino": (4, 8, 10, 12, 16, 19)}
_USUAL = (4, 8, 12, 16, 19)
_INCREASE = "Incremento no Valor de Habilidade"

CLASSES = {
    "barbaro": {1: "Fúria; Defesa sem Armadura", 2: "Ataque Imprudente; Sentido de Perigo", 3: "Caminho Primitivo; Frenesi",
                5: "Ataque Extra; Movimento Rápido", 6: "Fúria Inconsciente", 7: "Instinto Selvagem",
                9: "Crítico Brutal (1 dado)", 10: "Presença Intimidante", 11: "Fúria Implacável",
                13: "Crítico Brutal (2 dados)", 14: "Retaliação", 15: "Fúria Persistente", 17: "Crítico Brutal (3 dados)",
                18: "Força Indomável", 20: "Campeão Primitivo"},
    "bardo": {1: "Conjuração; Inspiração de Bardo (d6)", 2: "Pau pra Toda Obra; Canção de Descanso (d6)",
              3: "Colégio de Bardo; Especialização; Proficiências Adicionais; Palavras de Interrupção",
              5: "Inspiração de Bardo (d8); Fonte de Inspiração", 6: "Canção de Proteção; Segredos Mágicos Adicionais",
              9: "Canção de Descanso (d8)", 10: "Inspiração de Bardo (d10); Especialização; Segredos Mágicos",
              13: "Canção de Descanso (d10)", 14: "Segredos Mágicos; Perícia Inigualável", 15: "Inspiração de Bardo (d12)",
              17: "Canção de Descanso (d12)", 18: "Segredos Mágicos", 20: "Inspiração Superior"},
    "bruxo": {1: "Patrono Transcendental; Magia de Pacto; Bênção do Obscuro", 2: "Invocações Místicas", 3: "Dádiva do Pacto",
              6: "A Própria Sorte do Obscuro", 10: "Resistência Demoníaca", 11: "Arcana Mística (6º círculo)",
              13: "Arcana Mística (7º círculo)", 14: "Lançar no Inferno", 15: "Arcana Mística (8º círculo)",
              17: "Arcana Mística (9º círculo)", 20: "Mestre Místico"},
    "clerigo": {1: "Conjuração; Domínio Divino; Proficiência Adicional; Discípulo da Vida",
                2: "Canalizar Divindade (1/descanso); Expulsar Mortos-Vivos; Preservar a Vida",
                5: "Destruir Mortos-Vivos (ND 1/2)", 6: "Canalizar Divindade (2/descanso); Curandeiro Abençoado",
                8: "Destruir Mortos-Vivos (ND 1); Golpe Divino", 10: "Intervenção Divina",
                11: "Destruir Mortos-Vivos (ND 2)", 14: "Destruir Mortos-Vivos (ND 3)",
                17: "Destruir Mortos-Vivos (ND 4); Cura Suprema", 18: "Canalizar Divindade (3/descanso)",
                20: "Intervenção Divina Aprimorada"},
    "druida": {1: "Druídico; Conjuração", 2: "Forma Selvagem; Círculo Druídico; Truque Adicional; Recuperação Natural",
               3: "Magias do Círculo", 4: "Forma Selvagem Aprimorada", 6: "Caminho da Floresta",
               8: "Forma Selvagem Aprimorada", 10: "Proteção Natural", 14: "Santuário Natural",
               18: "Corpo Atemporal; Magias da Besta", 20: "Arquidruida"},
    "feiticeiro": {1: "Conjuração; Origem de Feitiçaria; Ancestral Dracônico; Resiliência Dracônica", 2: "Fonte de Magia",
                   3: "Metamagia", 6: "Afinidade Elemental", 10: "Metamagia", 14: "Asas de Dragão", 17: "Metamagia",
                   18: "Presença Dracônica", 20: "Restauração Mística"},
    "guerreiro": {1: "Estilo de Luta; Retomar o Fôlego", 2: "Surto de Ação (um uso)", 3: "Arquétipo Marcial; Crítico Aprimorado",
                  5: "Ataque Extra", 7: "Atleta Extraordinário", 9: "Indomável (um uso)", 10: "Estilo de Luta Adicional",
                  11: "Ataque Extra (2)", 13: "Indomável (dois usos)", 15: "Crítico Superior",
                  17: "Surto de Ação (dois usos); Indomável (três usos)", 18: "Sobrevivente", 20: "Ataque Extra (3)"},
    "ladino": {1: "Especialização; Ataque Furtivo (1d6); Gíria de Ladrão", 2: "Ação Ardilosa",
               3: "Arquétipo de Ladino; Mãos Rápidas; Andarilho de Telhados; Ataque Furtivo (2d6)",
               5: "Esquiva Sobrenatural; Ataque Furtivo (3d6)", 6: "Especialização", 7: "Evasão; Ataque Furtivo (4d6)",
               9: "Furtividade Suprema; Ataque Furtivo (5d6)", 11: "Talento Confiável; Ataque Furtivo (6d6)",
               13: "Usar Dispositivo Mágico; Ataque Furtivo (7d6)", 14: "Sentido Cego", 15: "Mente Escorregadia; Ataque Furtivo (8d6)",
               17: "Reflexos de Ladrão; Ataque Furtivo (9d6)", 18: "Elusivo", 19: "Ataque Furtivo (10d6)", 20: "Golpe de Sorte"},
    "mago": {1: "Conjuração; Recuperação Arcana", 2: "Tradição Arcana; Evocação Instruída; Esculpir Magias", 6: "Truque Potente",
             10: "Evocação Potencializada", 14: "Sobrecarga", 18: "Dominar Magia", 20: "Assinatura Mágica"},
    "monge": {1: "Defesa sem Armadura; Artes Marciais (1d4)", 2: "Ki; Movimento sem Armadura",
              3: "Tradição Monástica; Técnica da Mão Aberta; Defletir Projéteis", 4: "Queda Lenta",
              5: "Ataque Extra; Ataque Atordoante; Artes Marciais (1d6)", 6: "Golpes de Ki; Integridade Corporal",
              7: "Evasão; Mente Tranquila", 9: "Movimento sem Armadura Aprimorado", 10: "Pureza Corporal",
              11: "Tranquilidade; Artes Marciais (1d8)", 13: "Idiomas do Sol e da Lua", 14: "Alma de Diamante",
              15: "Corpo Atemporal", 17: "Palma Vibrante; Artes Marciais (1d10)", 18: "Corpo Vazio", 20: "Auto Aperfeiçoamento"},
    "paladino": {1: "Sentido Divino; Cura pelas Mãos", 2: "Estilo de Luta; Conjuração; Destruição Divina",
                 3: "Saúde Divina; Juramento Sagrado; Canalizar Divindade", 5: "Ataque Extra", 6: "Aura de Proteção",
                 7: "Aura de Devoção", 10: "Aura de Coragem", 11: "Destruição Divina Aprimorada", 14: "Toque Purificador",
                 15: "Pureza de Espírito", 18: "Auras Aprimoradas (9 m)", 20: "Halo Sagrado"},
    "patrulheiro": {1: "Inimigo Favorito; Explorador Natural", 2: "Estilo de Luta; Conjuração",
                    3: "Arquétipo de Patrulheiro; Presa do Caçador; Prontidão Primitiva", 5: "Ataque Extra",
                    6: "Inimigo Favorito e Explorador Natural (melhorias)", 7: "Táticas Defensivas", 8: "Pés Rápidos",
                    10: "Explorador Natural (melhoria); Mimetismo", 11: "Ataque Múltiplo", 14: "Inimigo Favorito (melhoria); Desaparecer",
                    15: "Defesa Superior do Caçador", 18: "Sentidos Selvagens", 20: "Matador de Inimigos"},
}
RACES = {
    "anao": "Visão no Escuro (18 m); Resiliência Anã (veneno); Treinamento Anão em Combate; Especialização em Rochas; "
            "Tenacidade Anã (+1 PV por nível); idiomas Comum e Anão",
    "elfo": "Visão no Escuro (18 m); Sentidos Aguçados (Percepção); Ancestral Feérico; Transe; Treinamento Élfico com Armas; "
            "um truque de mago; idiomas Comum, Élfico e mais um",
    "halfling": "Sortudo (rola de novo 1 natural); Bravura; Agilidade Halfling; Furtividade Natural; idiomas Comum e Halfling",
    "humano": "Idiomas Comum e mais um",
    "draconato": "Ancestral Dracônico; Arma de Sopro (2d6); Resistência a Dano; idiomas Comum e Dracônico",
    "gnomo": "Visão no Escuro (18 m); Esperteza Gnômica; Conhecimento de Artífice; Engenhoqueiro; idiomas Comum e Gnômico",
    "meio_elfo": "Visão no Escuro (18 m); Ancestral Feérico; Versatilidade em Perícia (duas); idiomas Comum, Élfico e mais um",
    "meio_orc": "Visão no Escuro (18 m); Ameaçador (Intimidação); Resistência Implacável; Ataques Selvagens; idiomas Comum e Orc",
    "tiefling": "Visão no Escuro (18 m); Resistência Infernal (fogo); Legado Infernal; idiomas Comum e Infernal",
}
BACKGROUNDS = {"Acólito": {"pericias": ["intuicao", "religiao"], "texto":
               "Abrigo dos Fiéis: os fiéis da sua divindade dão cura e abrigo a você e aos companheiros, e um estilo de vida "
               "modesto. Dois idiomas à escolha. Equipamento: símbolo sagrado, livro de preces, 5 varetas de incenso, "
               "vestes, roupas comuns e 15 po."}}
FEATS = {"Agarrador": {"texto": "Pré-requisito: Força 13. Vantagem nos ataques contra quem você agarra; com a ação, tenta "
                                "imobilizar quem agarra (outro teste de agarrar: os dois ficam impedidos)."}}


def gained(klass, level):
    """What a class gains at that level (a list of names)."""
    found = [part.strip() for part in CLASSES.get(klass, {}).get(level, "").split(";") if part.strip()]
    if level in ABILITY_LEVELS.get(klass, _USUAL) and klass in CLASSES:
        found.append(_INCREASE)
    return found
