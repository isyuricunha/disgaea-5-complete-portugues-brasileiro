![Arte oficial de Disgaea 5 Complete](https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/803600/header.jpg?t=1791656977)

# Disgaea 5 Complete em português brasileiro

**A rebelião atravessa os Netherworlds.**

[Steam](https://store.steampowered.com/app/803600/Disgaea_5_Complete/) · [Versões da tradução](https://github.com/isyuricunha/disgaea-5-complete-portugues-brasileiro/releases) · [Discord Vai Brasil](https://discord.gg/uFEwSMwUYb)

## Sobre o projeto

Void Dark avança sobre os Netherworlds. Killia reúne um grupo de rebeldes para enfrentar seu exército em um RPG tático em que a vingança convive com o humor da série. O projeto de tradução para PC tem como escopo os diálogos, as conversas especiais e os textos de sistemas, incluindo missões, equipamentos e habilidades.

## Download

Na página de [versões da tradução](https://github.com/isyuricunha/disgaea-5-complete-portugues-brasileiro/releases), procure pelo **PTBR.zip** em **Assets**. O pacote só aparece quando houver uma versão publicada. A descrição de cada versão indica as observações de compatibilidade.

## Instalação

1. Feche o jogo e localize sua pasta no Steam em **Gerenciar → Explorar arquivos locais**.
2. Guarde uma cópia de `Data/Script/talk.dat`, `Data/Skit/Skit_0.dat` e `Data/Database/Database_0.dat`. Use a cópia original correspondente à versão indicada na página de download.
3. Extraia **reconstruir.pyz** de **PTBR.zip** e mantenha o ZIP baixado. No PowerShell, na pasta do reconstrutor, use o comando abaixo com os caminhos do seu computador. É necessário Python 3.10 ou mais recente.

```powershell
python reconstruir.pyz --zip 'C:\Downloads\PTBR.zip' --game-root 'D:\Jogos\Disgaea 5 Complete' --output 'C:\Downloads\Disgaea5-PTBR'
```

4. Copie a pasta **Data** gerada para a pasta do jogo. Inicie o jogo com o idioma de texto em inglês para carregar os campos traduzidos.

Para atualizar, restaure primeiro os arquivos originais e aplique o pacote da nova versão. Para remover a tradução, restaure a cópia de segurança ou use a função de verificar a integridade dos arquivos no Steam.

## Compatibilidade e ajuda

O patch verifica os arquivos originais antes de gerar qualquer saída. Se houver divergência, consulte as versões publicadas e tente com uma instalação limpa da edição para PC. Compatibilidade com consoles e mods depende de testes específicos.

Para relatar um erro, informe a versão da tradução, onde o texto aparece e, se possível, inclua uma captura em [Issues](https://github.com/isyuricunha/disgaea-5-complete-portugues-brasileiro/issues) ou no [Discord Vai Brasil](https://discord.gg/uFEwSMwUYb). Conheça outros projetos no [portal de traduções](https://traducao.yuricunha.com/).

## Créditos

- Coordenação e manutenção: Yuri Cunha.
- Jogo: Nippon Ichi Software, Inc. e NIS America, Inc.

Apoio voluntário via Pix: `pix@yuricunha.com`.

## 📜 Licença

A [CC BY-NC-SA 4.0](LICENSE) se aplica à tradução original e à documentação na medida dos direitos que o projeto pode licenciar. A reutilização exige crédito e indicação de mudanças, limita o uso a fins não comerciais e requer licença igual ou compatível nas adaptações. Os direitos do jogo, de suas marcas e de seus recursos pertencem aos respectivos titulares.

A [permissão para integração oficial](GAME-DEVELOPER-PERMISSION.md) concede direitos adicionais ao desenvolvedor e à editora, com crédito. O [guia de contribuição](CONTRIBUTING.md) explica como registrar o consentimento de cada colaborador.
