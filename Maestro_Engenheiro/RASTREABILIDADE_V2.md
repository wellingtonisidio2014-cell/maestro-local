# Rastreabilidade v2 — Maestro Engenheiro

## Banco versão 2
- Tabela `execucoes_agentes`: id, projeto_id, agente, etapa, tentativa, modelo_solicitado,
  origem (real/simulada), tarefa_json, resposta_json, hash_tarefa, hash_resposta, duracao_ms,
  status (validada → aceita/rejeitada), motivo, criado.
- Só registra resposta que passou no contrato e de projeto existente. Resposta inválida não é registrada.
- Não guarda prompt de sistema. `modelo_solicitado` é o modelo pedido ao Ollama; não há prova
  automática do modelo efetivamente carregado.
- Gatilhos impedem excluir ou alterar registros; o status muda uma única vez.
- `verificar_execucoes()` recalcula os hashes e aponta adulteração.
- Bancos versão 1 continuam funcionando (sem registro). Bancos novos já nascem na versão 2.

## Migração (somente banco de testes)
    .venv/bin/python -B -m Maestro_Engenheiro.migracao status   --db ~/Maestro_Engenheiro_Testes/integracao.sqlite3
    .venv/bin/python -B -m Maestro_Engenheiro.migracao migrar   --db ... --confirmar "MIGRAR integracao.sqlite3 PARA V2"
    .venv/bin/python -B -m Maestro_Engenheiro.migracao reverter --db ... --confirmar "REVERTER integracao.sqlite3 PARA V1"
Recusa: esther_memoria, maestro_chats_11c, maestro_avaliacoes_11i, conversas_importadas,
engenheiro.sqlite3 e qualquer banco com o projeto 5554cc4bfbac. Backup verificado antes de mudar.

## Integração rastreável
    bash Maestro_Engenheiro/lote_integracao_v2.sh <id_do_projeto>
    .venv/bin/python -B -m Maestro_Engenheiro.integracao_v2 aprovar-entrega --projeto <id_do_projeto>
- O lote é retomável: continua do estado atual do projeto.
- Projetos preservados (recusados): integracao3agentes_v2, integracao3agentes_persistente, 5554cc4bfbac.
- Plano: alertas automáticos (arquivos afetados, reversão destrutiva, tabela não citada).
  O humano digita APROVO ou REJEITO O PLANO <id>; rejeitar pede novo plano sem gastar tentativa (até 3 por rodada).
  Linha vazia não decide nada; teclas digitadas durante o processamento são descartadas.
- Auditoria só é chamada se os testes do pacote passarem e houver respostas reais aceitas
  de Sistemas e Construção; senão, nenhuma tentativa é gasta.

## Auditoria
- 10 critérios fixos: 7 de processo e 3 de conteúdo (termos reais, escopo do plano, afirmações do candidato).
- Evidências geradas pelo Python, numeradas (E1, E2…). O auditor cita só os números (o contrato aceita
  apenas números existentes); o laudo do projeto recebe o texto exato. A resposta bruta fica em execucoes_agentes.
- Contrato com a análise primeiro e o veredito por último.
- Constatações mecânicas que obrigam o critério a ser false:
  siglas desconhecidas (ex.: "SSSL"), alertas de escopo do plano e afirmação de "três/todos os agentes
  registrados" quando, ao escrever o candidato, havia menos de 3.
- Laudo incoerente (veredito × checklist, destino, evidência inexistente, critério forçado marcado ok)
  é recusado e o auditor recebe uma nova chance com o motivo (máx. 2 chamadas), sem gastar tentativa.
  O Python nunca altera o veredito.
- Aprovação final é humana, separada: APROVO A ENTREGA <id>.

## Ollama
- Contexto: 4096 (Sistemas, Construção), 8192 (Validação).
- Tempo limite: 300 s, 600 s e 1200 s.
- Plano e laudo usam o contrato JSON como formato obrigatório.

## Limitação conhecida
O critério "afirmações do candidato" depende do julgamento do modelo de 4B, salvo o caso mecânico acima.

## Skills no banco de testes (skill_v2.py)
    bash Maestro_Engenheiro/lote_skill_v2.sh [id_da_skill] [versao]
    .venv/bin/python -B -m Maestro_Engenheiro.skill_v2 publicar --skill <id> --versao <versao>
- Usa só o banco de testes. O fluxo antigo `/engenheiro skill-*` continua no banco principal e não foi alterado.
- Importa as 9 propostas (nenhuma publicada). Testes determinísticos + suíte do pacote antes da auditoria;
  falha mecânica ou laudo incoerente mantêm a Skill como proposta.
- 7 critérios fixos de Skill, evidências numeradas, veredito por último, checagem de coerência;
  código ou comandos no texto obrigam o critério correspondente a ser false.
- O laudo e o seu hash vão para o histórico (evento skill_laudo). A auditoria de Skill não entra em
  execucoes_agentes, porque essa tabela exige um projeto.
- Publicação só com a frase exata APROVO A PUBLICAÇÃO DA SKILL <id> VERSÃO <versao>.
- Uma Skill publicada no banco de testes passa a ser enviada ao agente dela nas próximas execuções nesse banco.
