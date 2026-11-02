# MVP

Usuários: operadores de catálogo, revisores e administradores de contas VTEX.

## Auditorias

Entrada primária: IDs de produtos da conta verificada. Até 100 produtos por job, um ativo por conta. Ler também SKUs e especificações. Importação de arquivos fica fora do fluxo inicial.

Cinco frentes: completude, especificações, consistência entre campos, qualidade editorial e SEO do cadastro. Regras gerais sempre; atributos obrigatórios por categoria somente com perfil aprovado. Imagens, SEO técnico da loja, preços, estoque, promoções, frete e checkout não fazem parte.

Cada apontamento contém produto/SKU, regra e versão, campo, severidade, natureza, explicação, evidências e proposta ou pedido de confirmação. Naturezas: erro confirmado, possível inconsistência, melhoria editorial. Severidades: alta, média, baixa.

Revisões são append-only: aprovar, rejeitar ou ajustar. Exportar CSV/JSON somente das decisões aprovadas/ajustadas. Aplicar alterações exige fluxo separado. Erros de execução não são defeitos de catálogo nem aprovação.

## Acesso

Leitor consulta. Auditor inicia/cancela. Revisor aprova/exporta. Administrador gerencia perfis e orçamento. Escrita é uma capacidade adicional separada. Todas são aplicadas no backend, após comprovação VTEX.

## Aceite

Mesmo job consultável por dashboard, extensão, MCP e A2A. Fechar UI não interrompe job. Reiniciar worker recupera lease/checkpoint. Trocar conta não mistura dados. Chamada repetida com mesma chave não duplica job. Resultados sem IA são parciais. Aprovação não altera VTEX automaticamente.
