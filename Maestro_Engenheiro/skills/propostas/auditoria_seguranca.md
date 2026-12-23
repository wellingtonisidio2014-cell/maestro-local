# Auditoria de segurança

**ID:** auditoria_seguranca
**Agente responsável:** engenheiro_validacao
**Versão proposta:** 1.0.0
**Estado:** aguardando auditoria e aprovação humana

## Objetivo
Examina permissões, caminhos, entradas, segredos, rede e execução.

## Procedimento
Procure traversal, symlinks, SQL não parametrizado, injeção, subprocessos, acesso à rede e gravação não autorizada. Classifique severidade e evidência.

## Caso de teste
Entrada com ../: esperado rejeição e teste de regressão.

## Restrições
Não executar payload malicioso nem acessar dados pessoais.

## Publicação
Esta Skill é declarativa e não executa código. Não pode alterar permissões, instalar dependências ou publicar outras Skills.
