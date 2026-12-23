# Maestro Engenheiro — 0.2.0 (banco versão 2, rastreabilidade)

Equipe especializada local com **exatamente três agentes**:

1. `engenheiro_sistemas` — requisitos, arquitetura, planejamento e formatos de entrega.
2. `engenheiro_construcao` — implementação, integração, depuração e empacotamento.
3. `engenheiro_validacao` — auditoria independente, testes, segurança e qualidade.

Os agentes podem compartilhar o mesmo Ollama local, mas usam prompts e contratos distintos. O cliente permite apenas modelos locais previamente listados e descarrega o modelo após cada chamada (`keep_alive=0`). Nenhuma chamada ao Ollama ocorre durante importação ou inicialização do pacote.

## Skills iniciais

São nove Skills declarativas, três por agente. Cada uma possui ID, versão, descrição, procedimento, caso de teste, restrições e SHA-256. Neste pacote elas começam como **propostas**, não como Skills publicadas. O agente só recebe Skills que tenham passado por auditoria do Engenheiro de Validação, testes e aprovação humana explícita.

As Skills são instruções declarativas em Markdown; não contêm código executável. O sistema não usa `eval`, `exec`, shell ou importação de código de Skills.

## Fluxo de projeto

`aberto/arquitetura → plano → aprovação humana → construção → validação independente → aprovação humana final → entregue`

- O Engenheiro de Sistemas não implementa.
- O Engenheiro de Construção não audita nem aprova o próprio trabalho.
- O Engenheiro de Validação não altera os artefatos.
- Reprovação retorna à construção, até três tentativas; depois escala ao humano.
- Caminhos de artefatos são relativos ao staging e traversal é bloqueado.
- Builds e instaladores não são considerados concluídos sem validação real do artefato e do instalador.
- Operações críticas (instalação de dependências, alteração do sistema, exclusão, publicação/distribuição) exigem autorização específica.

## Versão 2 — rastreabilidade e integração real (dez/2026)

Detalhes completos em `RASTREABILIDADE_V2.md`. Resumo:

- **Banco versão 2:** tabela `execucoes_agentes` com a resposta validada de cada agente (modelo solicitado, origem real/simulada, tarefa, resposta, hashes SHA-256, tentativa, tempo e status). Registros não podem ser apagados nem alterados (gatilhos no SQLite). Bancos versão 1 continuam funcionando, sem registro.
- **Migração explícita** (`migracao.py`), com backup verificado e reversão. Recusa bancos pessoais, o `dados/engenheiro.sqlite3` e o projeto `5554cc4bfbac`.
- **Integração dos três agentes** (`integracao_v2.py` + `lote_integracao_v2.sh`): planejamento → aprovação ou rejeição humana do plano → construção → testes do pacote → auditoria independente → aprovação final humana separada.
- **Auditoria:** 10 critérios fixos (7 de processo e 3 de conteúdo), evidências numeradas geradas pelo Python, veredito gerado por último e checagem de coerência do laudo antes do registro.
- **Ollama:** contexto e tempo limite por agente; o plano e o laudo usam o contrato JSON como formato obrigatório.
- **Comprovado em execução real** no banco de testes: projetos `integracao3agentes_v3` e `integracao3agentes_v4` entregues, com as respostas dos três agentes registradas.

```bash
bash Maestro_Engenheiro/lote_integracao_v2.sh <id_do_projeto>
.venv/bin/python -B -m Maestro_Engenheiro.integracao_v2 aprovar-entrega --projeto <id_do_projeto>
```

## Banco e privacidade

O banco `dados/engenheiro.sqlite3` é exclusivo deste subsistema e permanece na versão 1 (não migrado). A integração v2 usa somente o banco de testes `~/Maestro_Engenheiro_Testes/integracao.sqlite3`. É criado apenas quando o usuário executa `preparar` ou inicializa o orquestrador. O pacote não abre bancos pessoais do Maestro, históricos importados, índices RAG ou o banco da biblioteca `Maestro_Skills` existente.

## Comandos locais

Na raiz do projeto:

```bash
.venv/bin/python -m Maestro_Engenheiro agentes
.venv/bin/python -m Maestro_Engenheiro skills
.venv/bin/python -m Maestro_Engenheiro preparar
.venv/bin/python -m Maestro_Engenheiro status
```

`preparar` cria o banco próprio e registra as nove propostas como `proposta`; não publica nem ativa nenhuma Skill.

## Integração ao chat principal

Após copiar a pasta para a raiz do projeto, a integração de `/engenheiro` pode ser aplicada com backup e verificação sintática:

```bash
.venv/bin/python -B -m Maestro_Engenheiro.integrar_esther --dry-run
.venv/bin/python -B -m Maestro_Engenheiro.integrar_esther
```

O integrador altera somente o ponto de roteamento de `esther.py`, exige um marcador único e cria backup antes da gravação. Se o arquivo não corresponder ao ponto de integração esperado, aborta sem modificá-lo.

## Exportar um projeto entregue

`/engenheiro exportar ID` grava os arquivos aprovados numa pasta nova em `~/Maestro_Projetos` (`exportacao.py`).

- Só funciona depois da aprovação humana da entrega.
- Confere de novo os caminhos e o SHA-256 de cada arquivo; nunca sobrescreve (uma segunda exportação cria outra pasta).
- Não executa nada e não marca arquivos como executáveis. `LEIA_PRIMEIRO_MAESTRO.txt` lista dependências, comandos propostos, riscos e hashes.

## Limites desta fase

Esta é a fundação dos agentes, contratos, catálogo e portões de autorização. Ainda não aplica automaticamente patches ao projeto, não executa código gerado, não instala dependências, não compila AppImage/.deb/.exe. Os comandos `/engenheiro` já estão integrados ao chat principal (`esther.py`). A aplicação dos artefatos dentro de um projeto existente e a compilação de pacotes permanecem para fases posteriores com staging isolado, aprovação e testes reais.

## Testes

```bash
.venv/bin/python -B -m unittest -v Maestro_Engenheiro.testes.teste_engenheiro
```

Os testes usam bancos temporários e dados fictícios; não chamam Ollama nem acessam bancos reais. São 91 testes (35 da fase inicial, 50 da versão 2 e 6 da exportação). Os testes que simulam o caminho real substituem o cliente Ollama e dizem isso na descrição.
