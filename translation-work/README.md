# Ferramentas de localização

Os adaptadores atuais cobrem **Data/Script/talk.dat** e **Data/Skit/Skit_0.dat**. Eles leem os originais da instalação e gravam as saídas em outro diretório. Requer Python 3.10+ e usa apenas a biblioteca padrão. Os testes passaram no Windows. Ubuntu 24.04 ARM64 e carregamento no jogo seguem sem verificação.

## Inspecionar e extrair no Windows

```powershell
python translation-work/toolkit.py inspect --game-root 'G:\Disgaea.5.Complete.v3528766'
python translation-work/toolkit.py export-dialogue --game-root 'G:\Disgaea.5.Complete.v3528766' --output EN
python -m unittest discover -s translation-work/tests -v
```

A extração exige um destino novo e produz um manifesto e lotes de até 500 registros. EN e translation-work/local estão excluídos do Git. Os lotes contêm texto original e referências em outros idiomas. Mantenha esses lotes localmente.

## Validar lotes e gerar um patch de diálogo

Use o diretório exportado como --workspace. O manifesto prende os lotes à fonte
local. Cada linha deve estar pendente com ptbr nulo ou aprovada com texto.
Os comandos de consulta recusam alterações de identidade, fonte, contexto,
inventário e marcações.

```powershell
python translation-work/toolkit.py check --game-root 'G:\Disgaea.5.Complete.v3528766' --workspace EN
python translation-work/toolkit.py status --game-root 'G:\Disgaea.5.Complete.v3528766' --workspace EN
python translation-work/toolkit.py build-dialogue --game-root 'G:\Disgaea.5.Complete.v3528766' --workspace EN --output dialogue-patch.json
```

O último comando só grava em um caminho novo e exige aprovação de todas as
falas. Ele gera um patch de diálogo para validação local. A montagem da
distribuição completa depende dos demais adaptadores.

## Aplicar traduções aprovadas

Passe um JSON com `source` igual ao SHA-256 do manifesto e `entries` contendo um
mapa de IDs para textos aprovados. O comando informa quais registros foram
aplicados, permanecem iguais ou foram rejeitados. Entradas válidas podem ser
gravadas mesmo quando o comando termina com código 1 por rejeições. Uma revisão
intencional de texto aprovado exige `--allow-replace`.

```powershell
python translation-work/toolkit.py apply --game-root 'G:\Disgaea.5.Complete.v3528766' --workspace EN --payload local-edits.json
python translation-work/toolkit.py recover --workspace EN
```

A gravação só substitui os lotes alterados. O diário SQLite local guarda os
bytes anteriores desses arquivos e verifica os hashes antes de gravar ou
recuperar. Após interrupção, recover restaura o estado anterior se todos os
arquivos ainda correspondem às versões que o diário conhece. Quando encontra
edições externas, preserva os dados e informa o conflito.

A retenção automática guarda até dez transações concluídas e até 512 MiB de
conteúdo anterior. O tamanho físico do arquivo SQLite também inclui páginas
reutilizáveis e metadados. O workspace deve estar fora da instalação.

## Comparar uma nova fonte de diálogo

```powershell
python translation-work/toolkit.py diff-dialogue --game-root 'D:\Jogos\Disgaea 5 Complete' --accepted-source 'EN\Data\Script\talk.dat' --workspace 'translation-work\local\dialogue'
```

O comando é de leitura e imprime JSON com falas movidas, alteradas, adicionadas
ou removidas. Use como fonte aceita uma cópia de talk.dat que corresponda ao
manifesto dos lotes atuais. O relatório pode conter texto original e traduções
anteriores e deve ficar no espaço local.

A comparação preserva aprovações para correspondências inequívocas dentro da mesma
cena. Quando falas repetidas se movem ou os seletores são indistinguíveis, as
entradas aparecem como ambíguas. Alterações únicas na mesma posição ficam
pendentes, com o texto anterior no relatório. A seção a seguir descreve como gravar a atualização.

## Atualizar a fonte aceita

```powershell
python translation-work/toolkit.py update-sources --game-root 'G:\Disgaea.5.Complete.v3528766' --workspace 'translation-work\local\dialogue' --dry-run
python translation-work/toolkit.py update-sources --game-root 'G:\Disgaea.5.Complete.v3528766' --workspace 'translation-work\local\dialogue'
python translation-work/toolkit.py sync --source-root EN --workspace 'translation-work\local\dialogue' --dry-run
```

A primeira atualização cria um workspace com uma cópia aceita de talk.dat.
Depois, `sync` compara o recurso colocado em EN/Data/Script/talk.dat com o
snapshot aceito, inclusive quando o arquivo em EN foi sobrescrito. Para atualizar
um workspace antes criado com `export-dialogue`, o snapshot correspondente
precisa ser restaurado antes de aplicar a atualização. Sem autodetecção ativa,
informe o caminho da instalação explicitamente. Uma build com hash inédito
exige verificação independente da fonte e confirmação por `--source-sha256`.

Cada atualização grava o snapshot aceito, os lotes afetados e o relatório de
forma recuperável. As falas reaproveitadas mantêm seus lotes. O diff mais recente
fica em source-diff.json no workspace local. Uma atualização pode deixar lotes
com menos de 500 falas para preservar as atribuições anteriores.

## Formato do patch de diálogo

O JSON do patch contém a versão de formato, o caminho fixo do recurso, os SHA-256 da origem e do resultado, além de um mapa de chaves de fala para as novas falas. Nenhum texto original ou contêiner da instalação é necessário dentro do patch. O comando apply-patch gera talk.dat em um destino novo fora da instalação, após validar os dois hashes.

## Cobertura atual

Os identificadores combinam seletores nativos com a posição da fala dentro da cena. Inserções ou reordenações dentro de uma cena exigem revisão antes de qualquer migração de tradução. Os IDs de falante, voz e placa de nome fornecem contexto técnico. Gênero, interlocutor e referente ainda dependem de verificação.

A exportação e a aplicação do patch são componentes de desenvolvimento. O fluxo de trabalho contínuo, os demais adaptadores, o versionamento e a publicação do ZIP ainda estão pendentes. Consulte o [briefing do jogo](docs/briefing-do-jogo.md) e a [análise dos formatos](docs/formato-localizacao.md).

## Preflight no Ubuntu ARM64

Depois do clone, execute python3 translation-work/doctor.py. O comando confere a plataforma, os hashes dos arquivos de código e a reconstrução de dados sintéticos. O teste equivalente passou no Windows com --windows-check. A execução no Ubuntu ARM64 ainda está pendente. O preflight cobre apenas o adaptador de diálogos atual.

## Conversas especiais

Use `--resource skit` com inspect, export-dialogue, check, status, apply,
build-dialogue e apply-patch. Mantenha um workspace local próprio para o
recurso. O limite é de 95 bytes UTF-8 por campo, contando marcações. Update-sources, sync e diff-dialogue também aceitam `--resource skit`.
O patch ainda é gerado por recurso.


## Textos do banco de dados

Use `--resource database` com inspect, export-dialogue, check, status, apply,
build-dialogue e apply-patch. São 49 tabelas e 34.656 unidades na instalação analisada, incluindo missões,
bestiário, títulos e listas de nomes. Os campos fixos expõem seu limite em
bytes. Os campos com ponteiros são regravados com os offsets ajustados.

O comando `dialogue-context --game-root <pasta> --id <id>` cruza o ID de
falante de talk.dat com char.dat. Slots do grupo ficam marcados como
dinâmicos. Gênero do falante, interlocutor e referente são dados distintos.
O comando deixa interlocutor e referente em aberto quando o vínculo não
está demonstrado.


### Trabalhar a partir do snapshot local

Para atualizar o banco, informe `--resource database`. Os recursos usam
workspaces separados e cada um guarda seu snapshot aceito. Depois de uma
importação, check, status, apply e build-dialogue podem usar esse snapshot
diretamente: mantenha `--workspace` e omita `--game-root`. Isso permite
trabalhar em outro computador com o workspace local previamente provisionado,
sem depender da instalação Windows. Os snapshots e os lotes com texto do
jogo permanecem fora do Git público.


## Montar e verificar a distribuição

Organize os três workspaces locais sob um diretório comum, com os nomes
`talk`, `skit` e `database`. Após aprovar todas as entradas, use:

```powershell
python translation-work/package.py build --workspaces 'translation-work/local' --output PTBR
python translation-work/package.py verify --distribution PTBR
python translation-work/package.py zip --distribution PTBR --output PTBR.zip
```

O build exige um destino novo e só o publica no sistema de arquivos depois
que os três recursos passarem. O ZIP inclui o manifesto e os três patches
sem uma pasta PTBR externa. Dados nativos originais e arquivos de trabalho
ficam fora do ZIP.

Para verificar a instalação em uma árvore separada com os arquivos originais:

```powershell
python translation-work/package.py reconstruct --zip PTBR.zip --game-root 'G:\Disgaea.5.Complete.v3528766' --output 'translation-work/local/reconstructed'
```

O comando exige a mesma versão dos três arquivos originais e monta os
arquivos reconstruídos na hierarquia Data/ do destino. O jogador também pode usar reconstruir.pyz diretamente do ZIP. A instalação
real continua somente leitura. A validação rápida do diretório e do ZIP confere
inventário e hashes do build. A revalidação contra fontes e lotes privados
continua sendo feita pelo build local.


## Verificação para release

O workflow de publicação compara os patches com release-sources.json.
O inventário foi derivado da build 3528766 após validar a reconstrução
sem alterações dos três recursos. Ele contém os hashes dos originais,
a quantidade de entradas e o hash da lista de IDs de cada recurso.
Um pacote com uma entrada removida é recusado mesmo se o manifesto
interno do pacote tiver sido recalculado. Para repetir a checagem:

```powershell
python translation-work/package.py verify --distribution PTBR --release-inventory translation-work/release-sources.json
```

O inventário comprova a cobertura dos recursos mapeados. A qualidade
linguística e o suporte a uma build nova continuam dependendo de revisão e
validação dos originais correspondentes.


## Pacote com arquivos completos

O ZIP escolhido para os jogadores contém os quatro arquivos nativos sob
`Data/`. O diretório de patches continua como intermediário local
para validar as aprovações e reconstruir os recursos. Use um arquivo de
menu do teste validado, cujo SHA-256 está em native_package.py, e uma
instalação original da build 3528766.

```powershell
python translation-work/native_package.py --distribution PTBR --game-root '<pasta do jogo>' --menu '<ANM_HI_EN.dat do teste>' --output PTBR.zip
```

O script valida os originais, a cobertura dos patches, o arquivo do menu e
os hashes dos quatro membros do ZIP. O workflow publica esse ZIP a partir dos checkpoints completos na main.

### Reproduzir a textura do menu

Use o ANM_HI_EN.dat original da build 3528766 como entrada. Na máquina
em que o teste foi instalado, use o backup original fora da pasta do jogo.
O reconstrutor usa apenas Python padrão e os novos pixels presentes em
menu-labels.json. O resultado é conferido contra o hash do arquivo
validado visualmente no jogo.

```powershell
python translation-work/menu_texture.py --original '<ANM_HI_EN.dat original>' --output 'translation-work/local/ANM_HI_EN.menu.dat'
```

Para continuar em outra máquina, disponibilize localmente os quatro
originais: Data/Script/talk.dat, Data/Skit/Skit_0.dat,
Data/Database/Database_0.dat e Data/Anime/ANM_HI_EN.dat. Os três primeiros
alimentam update-sources e a construção dos lotes. O quarto gera a textura
do menu e só entra no empacotamento final. Antes da tradução em volume,
execute o doctor e consulte o briefing. A execução real do workflow ainda precisa ser verificada.

### Publicação pela main

A publicação lê os três checkpoints em `translation-work/checkpoints/pc-3528766/`.
Progresso incompleto encerra a execução sem gerar release ou baixar o jogo pelo
LFS. Quando os IDs aprovados correspondem ao inventário, a execução busca o
ANM original, reconstrói o menu com os rótulos do repo, gera os quatro arquivos
nativos e confere o ZIP antes do upload. O GitHub recebe um único ativo
`PTBR.zip`. Alterações às traduções ou ao menu geram nova versão.


Os IDs 14000 a 14100 de StringListDataBase.dat são páginas de caracteres
da seleção de nomes. A release mantém os valores originais e confere a
cobertura dos demais IDs. Para gerar o ZIP com checkpoints completos sem
publicar, execute `python translation-work/release.py --build-only PTBR.zip`.
