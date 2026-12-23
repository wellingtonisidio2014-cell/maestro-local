# Guia do Maestro Local — Linux Mint

Atualizado em 22/12/2026. Este é o guia atual. Os arquivos `LEIA_*.txt` da pasta são históricos
(a maioria é da época do Windows/PyCharm) e foram mantidos sem alteração.

## 1. Abrir

- **Área de trabalho:** clique em **Maestro Local** (ou **Maestro Memória**, que abre já mostrando as memórias).
- **Menu do Linux:** procure por **Maestro Local**.
- **Terminal:**
  ```bash
  "$HOME/Área de trabalho/Maestro_Linux/INICIAR_MAESTRO.sh"
  ```

O Ollama inicia sozinho com o computador. Se o Maestro disser que o modelo não responde:
```bash
systemctl status ollama
```

## 2. Usar

Digite ou fale. Para falar, ligue **Chamar Maestro** e diga **"Maestro"** seguido da pergunta
(ou "Maestro", uma pausa, e a pergunta em até 12 segundos). Enquanto o Maestro fala, o microfone fica fechado.

**Reconhecimento de voz:** desde 22/12/2026 a janela usa o Whisper small (local, `modelos/faster-whisper-small`) para entender cada frase; o Vosk só percebe quando você começa e termina de falar. Teste real: "Maestro" reconhecido em 7 de 8 frases e 9 de 10 frases certas (antes, só Vosk: cerca de 2 de 8). A resposta demora uns 2,4 s a mais depois que você termina de falar. Para voltar ao Vosk sozinho, abra o Maestro com `MAESTRO_WHISPER=0`. O modelo Whisper não entra no backup (pode ser baixado de novo).

Dica de microfone: se ele não reconhecer o nome, baixe o volume de entrada do microfone para cerca de 50%
nas Configurações de Som. Volume no máximo satura o som e atrapalha o reconhecimento.

### Comandos do dia a dia

| Comando | O que faz |
|---|---|
| `/rapido` e `/detalhado` | rápido: 1.7b, cerca de 2 s, pode errar fatos. Detalhado: perguntas gerais vão ao 4b-instruct, cerca de 18 s, 20/20 no teste de 21/12/2026. Use `/detalhado` para fatos |
| `Lembre que ...` | grava uma lembrança |
| `/memorias` | mostra as lembranças |
| `/apagar N`, `/esquecer tudo`, `/limpar historico` | apagam lembranças/histórico — sempre pedem confirmação |
| `Abrir calculadora`, `Abrir bloco de notas`, `Abrir explorador` | os únicos programas que o Maestro abre |
| `/status`, `/desempenho`, `/testevoz` | situação, tempos e teste do áudio |
| `/aula tema` | aula com a sua biblioteca (ex.: `/aula print`) |

### Agentes

`/agente <nome> <pedido>` — até 300 caracteres.

| Agente | Exemplo |
|---|---|
| professor | `/agente professor Explique o laço for em Python.` |
| programador | `/agente programador Revise este código: print(2+2)` |
| analista | `/agente analista Compare 12 e 18.` |
| redator | `/agente redator Escreva um convite para uma aula.` |
| memoria | `/agente memoria decisões anteriores do projeto Maestro` |
| pesquisador | `/agente pesquisador Python` |
| supervisor, planejador, seguranca | conferem um plano: `/agente planejador ensino: Explique Python; redacao: Crie um convite` |
| verificador | `/agente verificador documental: Python` |

Modelos: redator, programador e analista usam o `qwen3:4b-instruct` (melhor texto, ~6 a 25 s); o professor usa o `qwen3:1.7b` (~12 a 20 s). Para mudar: `MAESTRO_AGENTES_4B=1` (todos no 4b) ou `MAESTRO_AGENTES_4B=0` (todos no 1.7b).

Os agentes **só respondem**: não executam código, não alteram arquivos e não usam a internet.
`/agente analista projetos` lista seus projetos e quantas conversas estão classificadas em cada um (lê o banco só para leitura, sem modelo). O `verificador` diz o que foi conferido: no histórico, cada fonte é reconferida no banco de conversas; nos documentos, cada trecho citado é reconferido no banco de documentos.

### Maestro Engenheiro (criar projetos)

`/engenheiro` mostra todos os comandos. O caminho é: `novo` → `planejar` → `aprovar-plano` → `construir` → `validar` → `aprovar-entrega` → `exportar`.
`/engenheiro exportar ID` grava os arquivos do projeto entregue numa pasta nova em `~/Maestro_Projetos`. Nada é executado e nada é sobrescrito.

### Autonomia (sempre consultiva)

- `/autonomia planejar <pedido>` → mostra o plano; `/autonomia aprovar ID` libera **uma** consulta;
  `/autonomia cancelar ID` cancela. O plano expira em 10 minutos.
- `/equipe171 autonomia planejar: pedido | pedido` → até 3 subtarefas e 4 gerações.
- Pedidos de apagar, instalar, executar, baixar, enviar, internet ou senha são recusados.

## 3. Onde ficam seus dados

| Arquivo | Conteúdo |
|---|---|
| `esther_memoria.sqlite3` | lembranças e histórico |
| `maestro_chats_11c.sqlite3` | conversas da interface |
| `maestro_avaliacoes_11i.sqlite3` | avaliações das respostas |
| `Maestro_Dados/conversas_importadas.sqlite3` | conversas importadas (ChatGPT/Claude) |
| `Maestro_Dados/documentos_maestro.sqlite3`, `indice_semantico.sqlite3` | biblioteca e busca (RAG) |

Só o seu usuário pode ler esses arquivos (permissão 700, ajustada em 21/12/2026).

## 4. Backup

Feche o Maestro e rode:
```bash
cd "$HOME/Área de trabalho/Maestro_Linux"
.venv/bin/python protecao_maestro.py backup
```
O ZIP vai para `~/Maestro_Backups`, já conferido com SHA-256. Para conferir um backup depois:
```bash
.venv/bin/python protecao_maestro.py verificar "$HOME/Maestro_Backups/NOME_DO_ARQUIVO.zip"
```
**Backup automático:** depois de instalado (`bash "$HOME/Área de trabalho/Maestro_Linux/instalar_backup_automatico.sh"`), o computador confere todo dia às 13:17 (ou ao ligar, se estava desligado) se o último backup tem 7 dias ou mais. Se tiver e o Maestro estiver fechado, faz um backup novo, verifica e avisa na tela. Nenhum backup é apagado: acima de 8, ele só lembra você de apagar os antigos. Registro em `~/Maestro_Backups/backup_automatico.log`. Para desligar: o mesmo comando com `--remover`.

Recomendação: copie o ZIP mais recente para um pendrive ou HD externo de vez em quando.
O ZIP contém sua memória: não compartilhe.

Para recuperar, o programa extrai numa pasta **nova** e nunca sobrescreve o Maestro em uso:
```bash
.venv/bin/python protecao_maestro.py preparar-recuperacao ARQUIVO.zip --destino "$HOME/Maestro_Recuperado"
```

## 5. Testar tudo

```bash
"$HOME/Área de trabalho/Maestro_Linux/TESTAR_MAESTRO.sh"
```
Roda as 8 suítes (RAG, regressão, consulta, Maestro Engenheiro, agentes, segurança, roteamento, voz — 352 testes em 22/12/2026),
sem chamar o Ollama e sem tocar nos seus bancos (o script confere o SHA-256 deles antes e depois).

## 6. O que o Maestro precisa

- **Ollama** com `qwen3:1.7b` (principal), `qwen3:4b-instruct-2507-q4_K_M` (programação e raciocínio)
  e `embeddinggemma` (busca na memória). `qwen2.5:3b` é opcional.
- **Voz:** `modelos/vosk-model-small-pt-0.3` (ouvir) e `modelos/maestro/pt_BR-faber-medium.onnx` (falar).
- **Python:** `.venv` do projeto (lista em `requirements_linux.txt`) e, para os agentes,
  `~/Maestro_Ambiente_Linux/venv` com LangGraph (lista em `requirements_agentes_linux.txt`).

## 7. Regras que o projeto segue

- Nada de código gerado por modelo é executado automaticamente.
- Bancos pessoais não são alterados por testes nem por migrações; antes de editar qualquer arquivo, é feito backup.
- Os modelos rodam só neste computador (Ollama em `127.0.0.1`).

## 8. Instalar em outro computador (ou depois de formatar)

1. Recupere o backup numa pasta nova: `python3 protecao_maestro.py preparar-recuperacao ARQUIVO.zip --destino "$HOME/Maestro_Recuperado"` e coloque a pasta do projeto em `~/Área de trabalho/Maestro_Linux`.
2. Veja o que falta, sem mudar nada: `bash "$HOME/Área de trabalho/Maestro_Linux/instalar_maestro.sh"`
3. Se ele pedir, rode o `sudo apt install ...` que ele mostrar e instale o Ollama pelo site oficial.
4. Instale o resto: o mesmo comando com `--instalar`. Ele pergunta antes de cada download grande
   (modelos do Ollama, Whisper) e termina rodando todos os testes.
