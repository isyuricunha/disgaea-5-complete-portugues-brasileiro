# Formato de localização de Disgaea 5 Complete

A instalação Windows analisada está em uma pasta identificada como build 3528766. Inglês é a base de trabalho. O motor e a seleção de idioma em tempo de execução ainda precisam de confirmação.

| Caminho na instalação | Resultado observado |
| --- | --- |
| Data/Script/talk.dat | Binário com textos em inglês e francês. Identidade de unidades, referências a falantes e limites dos campos em investigação. |
| Data/Script/script.dat | Binário com cabeçalho próprio. O vínculo entre comandos e falas precisa ser confirmado. |
| Data/Skit/Skit_0.dat | NISPACK com 109 membros nomeados. |
| Data/Database/Database_0.dat | NISPACK com 90 tabelas, incluindo personagens, eventos e interfaces de sistemas. |
| Data/Start/Start_EN.dat | NISPACK com dois membros, incluindo Texture_opt.dat. Glifos e textos de interface gráfica precisam ser localizados. |
| Data/Movie/dis5_en.wmv | Vídeo original. |

Os NISPACK inspecionados usam cabeçalho de 16 bytes e entradas de 44 bytes por membro. Após decodificar a transformação de bytes, cada entrada contém nome, deslocamento, tamanho e um valor atualmente preservado como opaco. A ferramenta verifica a tabela e a recodificação sem alterações. Mudanças de tamanho, alinhamento, compressão interna e carregamento pelo jogo ainda precisam de testes.

Execute no Windows com Python 3.10+:

```powershell
python translation-work/inspect_native.py --game-root 'G:\Disgaea.5.Complete.v3528766'
```

## Conversas especiais

Na build analisada, cada um dos 109 membros de Skit_0.dat tem um cabeçalho de
90 bytes e registros de 2.912 bytes. A partir do byte 1.472 de cada registro há
três conjuntos de texto. Cada conjunto tem cinco campos de 96 bytes, na ordem
japonês, inglês, francês, chinês e coreano. Os campos usam UTF-8 e terminador
nulo, com até 95 bytes de texto. Campos ingleses vazios são mantidos como estão.

Foram extraídas 3.435 falas inglesas. O identificador usa o membro e as posições
do comando e da linha. O contexto guarda um hash da parte não textual do
comando e não atribui falante até que o vínculo seja verificado. O adaptador
preserva tamanho, offsets e dados não editados. O carregamento no jogo ainda
precisa de verificação.


## Tabelas de campos fixos

O adaptador reconhece char.dat, charhelp.dat, item.dat, magic.dat,
CheatShopInformation.dat e music.dat. A identidade usa tabela, ID nativo e
campo. Chaves repetidas ficam explícitas nos metadados, com um ordinal
apenas para distingui-las na versão atual. Os campos ingleses usam slots
UTF-8 terminados em nulo. A edição conserva tamanho, posições e outros
idiomas. A seção seguinte descreve a cobertura das tabelas com ponteiros.

A comparação dos IDs de falantes com char.dat confirmou vínculos como
10 (Killia) e 40 (Seraphina). O byte 888 da ficha registra a categoria
do personagem. Só as categorias conhecidas expõem gênero de referência.
Slots do grupo podem variar em execução. Essa evidência descreve o
falante, e não resolve a concordância de um terceiro mencionado na fala.

Referência técnica: [esquemas de banco do D5 Mod Kit](https://github.com/eraser4521/D5ModKit/tree/main/d5lib/schemas).


## Tabelas de texto com ponteiros

Skill.dat, StringListDataBase.dat, TownEditMessageDataBase.dat,
WishDataBase.dat e WorldMapHelpDataBase.dat usam ponteiros de 32 bits
relativos ao byte 4 do membro. O adaptador recalcula os ponteiros após
substituições e ajusta o contador de caracteres da StringListDataBase.
O arquivo NISPACK mantém ordem, alinhamento de 2.048 bytes e demais
metadados. Os membros não editados conservam seu conteúdo.

A identidade de WorldMapHelpDataBase é posicional. Mudanças de ordem
precisam de revisão antes de reaproveitar traduções. As demais tabelas
com ponteiros e formatos especiais ainda precisam ser analisadas.


## Cobertura ampliada do banco

As tabelas de missões, bestiário, personagens, inimigos, itens, grupos,
lojas e DLC agora fazem parte da extração. As tabelas de ponteiros mantêm
referências internas como rótulos de DLC, sem expor esses rótulos como
campos traduzíveis. Listas de nomes gerados em name.dat são independentes
por idioma. A extração só publica índices da lista inglesa e não associa
nomes de outra língua pela posição.

Flags internas e caminhos de objetos permanecem fora dos lotes. Os demais
membros do contêiner continuam preservados.
