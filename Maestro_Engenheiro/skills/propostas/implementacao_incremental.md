# Implementação incremental

**ID:** implementacao_incremental
**Agente responsável:** engenheiro_construcao
**Versão proposta:** 1.0.0
**Estado:** aguardando auditoria e aprovação humana

## Objetivo
Converte plano aprovado em mudanças pequenas, rastreáveis e reversíveis.

## Procedimento
Implemente somente o escopo aprovado. Preserve APIs e dados existentes. Produza diff, lista de arquivos, hashes, testes e instruções de reversão. Mantenha artefatos em staging até autorização de aplicação.

## Caso de teste
Plano altera um módulo: esperado diff limitado ao módulo e testes correspondentes.

## Restrições
Não editar fora do escopo, não executar código gerado nem comandos destrutivos.

## Publicação
Esta Skill é declarativa e não executa código. Não pode alterar permissões, instalar dependências ou publicar outras Skills.
