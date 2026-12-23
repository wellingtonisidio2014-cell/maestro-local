# Validação de artefato e instalador

**ID:** validacao_artefato
**Agente responsável:** engenheiro_validacao
**Versão proposta:** 1.0.0
**Estado:** aguardando auditoria e aprovação humana

## Objetivo
Verifica o pacote final em ambiente limpo antes da entrega.

## Procedimento
Confira existência, tipo, hash, arquitetura, dependências, inicialização, instalação, atualização e remoção. Teste cada alvo real; se não houver ambiente, marque como não validado.

## Caso de teste
AppImage disponível: esperado verificar permissão de execução e inicialização em ambiente de teste.

## Restrições
Não aprovar artefato apenas por compilação bem-sucedida.

## Publicação
Esta Skill é declarativa e não executa código. Não pode alterar permissões, instalar dependências ou publicar outras Skills.
