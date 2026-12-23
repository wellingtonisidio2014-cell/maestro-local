# Empacotamento multiplataforma

**ID:** empacotamento_multiplataforma
**Agente responsável:** engenheiro_construcao
**Versão proposta:** 1.0.0
**Estado:** aguardando auditoria e aprovação humana

## Objetivo
Planeja e valida builds e instaladores para Linux e Windows.

## Procedimento
Identifique runtime, dependências, recursos, arquitetura e ferramentas disponíveis. Gere Linux portátil, AppImage e .deb quando viável; Windows .exe, instalador e portátil quando viável. Registre checksums.

## Caso de teste
Projeto Linux: esperado artefato e plano de teste de instalação/remoção em ambiente isolado.

## Restrições
Não instalar ferramentas, alterar o sistema ou declarar artefato pronto sem validação.

## Publicação
Esta Skill é declarativa e não executa código. Não pode alterar permissões, instalar dependências ou publicar outras Skills.
