# Depuração controlada

**ID:** depuracao_controlada
**Agente responsável:** engenheiro_construcao
**Versão proposta:** 1.0.0
**Estado:** aguardando auditoria e aprovação humana

## Objetivo
Investiga falhas com reprodução mínima e correção isolada.

## Procedimento
Registre entrada, saída esperada, saída observada e traceback. Reproduza com dados fictícios em ambiente temporário. Corrija uma causa por vez e execute regressões.

## Caso de teste
Falha reproduzível num teste: esperado teste mínimo, causa sustentada por evidência e correção isolada.

## Restrições
Não usar bancos pessoais ou dados reais sem autorização explícita.

## Publicação
Esta Skill é declarativa e não executa código. Não pode alterar permissões, instalar dependências ou publicar outras Skills.
