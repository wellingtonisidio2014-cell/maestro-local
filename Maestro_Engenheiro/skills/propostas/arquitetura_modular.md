# Arquitetura modular

**ID:** arquitetura_modular
**Agente responsável:** engenheiro_sistemas
**Versão proposta:** 1.0.0
**Estado:** aguardando auditoria e aprovação humana

## Objetivo
Propõe componentes, contratos, dependências e limites de responsabilidade.

## Procedimento
Mapeie componentes existentes antes de propor novos. Prefira reutilizar módulos estáveis, interfaces pequenas e baixo acoplamento. Registre fluxo de dados, falhas e compatibilidade.

## Caso de teste
Pedido: adicionar exportação PDF a app existente. Esperado: identificar camada de exportação e interface existente, sem reescrever o app.

## Restrições
Não afirmar que arquitetura foi implementada ou testada.

## Publicação
Esta Skill é declarativa e não executa código. Não pode alterar permissões, instalar dependências ou publicar outras Skills.
