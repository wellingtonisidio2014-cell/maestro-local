# Maestro Local

Assistente de inteligência artificial em português que funciona no seu próprio computador, por texto ou por voz.
Suas conversas ficam com você, sem mensalidade.

![Janela do Maestro Local](docs/tela.png)

## O que ele faz

- **Conversa** por texto ou voz: diga "Maestro" e faça a pergunta
- **Lembra** do que você pede, e você pode ver e apagar as lembranças
- **Consulta seus documentos** e mostra os trechos usados
- **Pesquisa conversas** importadas do ChatGPT e do Claude
- **Tem 10 agentes**, como professor, programador, redator e analista
- **Ajuda a criar projetos** com o Maestro Engenheiro, sempre com a sua aprovação

Os agentes só respondem: não executam código, não alteram arquivos e não acessam a internet.

## Limites

- Feito para Linux e testado em um único notebook, sem placa de vídeo dedicada
- O modo rápido acertou 15 a 16 de 20 perguntas de conhecimento; o detalhado, 20 de 20
- Não pesquisa na internet, não roda no celular e não lê PDF escaneado

Confira sempre as informações importantes.

## O que você precisa

- Linux (testado no Linux Mint 22.3) e Python 3.10 ou mais novo
- Alguns GB livres para os modelos
- Internet na instalação

## Instalar

1. Baixe o projeto pelo botão verde **Code → Download ZIP** e extraia. Mude o nome da pasta para
   `Maestro_Linux` e coloque na `Área de trabalho`. Ou use o Git:

       git clone https://github.com/wellingtonisidio2014-cell/maestro-local.git "$HOME/Área de trabalho/Maestro_Linux"

2. Instale o Ollama: https://ollama.com/download
3. Veja o que falta (não muda nada):

       bash "$HOME/Área de trabalho/Maestro_Linux/instalar_maestro.sh"

4. Se aparecer uma linha com `sudo apt install`, copie e rode essa linha.
5. Instale o restante. Responda `s` para cada item que quiser:

       bash "$HOME/Área de trabalho/Maestro_Linux/instalar_maestro.sh" --instalar

6. Abra **Maestro Local** no menu do Linux.

## Primeiros comandos

- `/detalhado` deixa as respostas mais confiáveis; `/rapido` deixa mais rápidas
- `Lembre que ...` guarda uma lembrança; `/memorias` mostra todas
- `/agente professor Explique o laço for em Python.`
- `/engenheiro` mostra como criar projetos

O manual completo está em `GUIA_MAESTRO_LINUX.md`.

## É normal no começo

Os agentes `memoria` e `pesquisador`, o `/agente analista projetos` e o `/aula` podem recusar pedidos
enquanto você não tiver conversas importadas ou documentos na biblioteca.

## Modificar

Faça uma cópia antes, mude uma parte pequena por vez e rode os 352 testes:

    bash "$HOME/Área de trabalho/Maestro_Linux/TESTAR_MAESTRO.sh"

- `maestro_gui.py`: janela
- `esther.py`: motor da conversa (não mude o nome do arquivo)
- `maestro_modelos_15.py`: escolha do modelo
- `maestro_agentes_linux_46d.py`: agentes
- `Maestro_Engenheiro/`: criação de projetos

Os módulos das pastas `*_45A`, `*_45B` e `*_45C` são conferidos por SHA-256. Se você os alterar, o Maestro pode recusá-los.

## Autor

Idealizado por Wellington Isidio.

## Licença

MIT. Você pode usar, copiar, modificar, distribuir e vender, desde que mantenha o aviso de autoria.
O programa é entregue sem garantia. O texto completo está no arquivo `LICENSE`.

A licença MIT vale para o código do Maestro. O Ollama, os modelos de IA, as vozes e os pacotes Python
são baixados à parte e têm licenças próprias.
