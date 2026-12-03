# LSH DATA BANK

**O terminal de campanha do Motus Ultimatum.** Mapa de operações, fichas, batalhas táticas, pesquisa e chat num só app para Windows, ligado ao bot do Discord.

![Batalha tática no LSH](img/readme/batalha.png)

## O que ele faz

- **Mapa de operações**: territórios em disputa entre LSH, governo e organização inimiga. Gaste BP para reconhecer, conquistar, defender e extrair.
- **Batalha tática**: grade com paredes, cobertura, água e névoa; iniciativa, reações (esquiva, bloqueio, contra-ataque) e ataques em linha, cone, área ou corrente.
- **Fichas**: atributos, poderes, dados custom e inventário. São as mesmas fichas do bot do Discord (`!ficha`).
- **Pesquisa**: 5 árvores de tecnologia pagas com DADOS, com bônus que valem na ficha.
- **Arsenal e recursos**: carrinho de compras, loadout padrão e storage.
- **Mensagens, esquadrões e documentos**: chat em grupo, anexos e um arquivo com níveis de acesso.

| | |
|---|---|
| ![Mapa de operações](img/readme/mapa.png) | ![Ficha](img/readme/fichas.png) |
| **Mapa de operações** | **Fichas** |
| ![Árvore de pesquisa](img/readme/pesquisa.png) | ![Batalha](img/readme/batalha.png) |
| **Pesquisa** | **Batalha** |

## Começar

**[⬇ Baixar a última versão](https://github.com/GabrielrMarcolan/ProjectConsole/releases/latest)**: o `LSH-Setup_X.Y.Z.exe`. A partir da 11.0.12, o LSH se atualiza sozinho ao abrir.

**Jogador**

1. Instale o **LSH-Setup**.
2. Em **CHOOSE DATABASE**, escolha o jogo, ou use **JOIN WITH INVITE CODE** com o código que o GM mandou.
3. Entre com o usuário e a senha que o GM criou.

**GM de um grupo novo**

1. Instale o LSH-Setup e clique em **CREATE DATABASE**. O jogo fica hospedado no seu PC.
2. Escolha quem pode entrar: só este PC, a mesma rede ou uma VPN (Tailscale).
3. Mande o **código de convite** (`LSH1-...`) para cada jogador em particular. Ele contém a senha do banco.

## Requisitos

- Windows 10 ou 11.
- Para jogar à distância: o PC do GM ligado, e todos na mesma VPN (Tailscale) ou na mesma rede.

## Sistemas

| Sistema | Estado |
|---|---|
| Motus Ultimatum | completo |
| D&D 5e | em desenvolvimento |

## Documentação

- [Guia do jogador](docs/GUIA-DO-JOGADOR.md): todas as regras, telas e comandos (console e Discord).
- [README-DEV](README-DEV.md): build, banco de dados e servidor.

## Créditos

This work includes material taken from the System Reference Document 5.1 (“SRD 5.1”) by Wizards of the Coast LLC, available at https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 is licensed under the Creative Commons Attribution 4.0 International License (CC BY 4.0). Adapted and partly translated into Portuguese; structured data from 5e-bits/5e-database (MIT).
