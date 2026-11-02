# Operação local

## Backend automático da extensão

A mesma build usa `http://localhost:8000` quando `/ready` responde `{"status":"ready"}` em até dois segundos. Se o backend local estiver indisponível, o novo login usa a URL pública HTTPS embutida no build. Essa URL vem de `VTEX_BACKEND_URL`, do antigo `VITE_BACKEND_URL` ou, na ausência deles, de `PUBLIC_URL` no `.env` da raiz, nessa ordem. Também é possível declarar `VTEX_BACKEND_URL=${PUBLIC_URL}` no `.env`; nenhuma chave ou token do backend é incluído no frontend.

Execute `pnpm build` na raiz e distribua a mesma pasta `apps/browser-extension/dist` para os outros computadores. O manifest autoriza somente localhost e a origem pública configurada. O túnel, o computador servidor e seus containers precisam continuar ativos. O backend deve permitir em `CORS_ORIGINS` a origem real da extensão em cada computador. Alterar a URL de um Quick Tunnel exige nova build e reconexão dos clientes remotos.

A escolha ocorre antes de iniciar o login, sem credenciais no teste de disponibilidade. Tentativa PKCE, conclusão, cancelamento, sessão, renovação e chamadas permanecem vinculados à URL escolhida. Não há troca automática de servidor durante uma sessão autenticada; para escolher novamente, reconecte a conta. Sem URL pública configurada, o modo somente local continua funcionando.

Auditorias de produto agora têm seleção de análises e JSON v2 por tipo. Consulte [product-audits.md](product-audits.md) para fontes, limites, coleta histórica opt-in, migração 0006 e Chromium/GROQ_VISION_MODEL. A extensão deve ser reconstruída/recarregada e o Admin preparado novamente após a atualização da UI compartilhada.

## Configuração

Execute scripts/setup.py uma vez. Segredos não são exibidos. Preserve CREDENTIAL_KEY e BACKUP_KEY fora do repositório; perdê-los impede recuperar tokens/backups.

VTEX_CREDENTIALS_JSON é opcional para uso padrão (padrão {}). Qualquer conta com identidade Admin e leitura de catálogo verificadas recebe read, audit e review, permitindo auditoria, revisão e exportação sem cadastrar conta ou usuário e sem app Admin customizado. Login e auditorias usam o token do usuário por padrão; AppKey/AppToken são opcionais. Para conceder administração explicitamente:

    {"hibrido":{"user_capabilities":{"ID_REAL":["admin"]}}}

Para usar credenciais de integração nas leituras do worker, configure explicitamente o modo:

    {"hibrido":{"background_auth":"integration","app_key":"CONFIGURAR","app_token":"CONFIGURAR","user_capabilities":{"ID_REAL":["admin"]}}}

Mesmo no modo integration, o usuário é autenticado e autorizado primeiro e continua sujeito a revalidação. Configurar apenas app_key/app_token não muda o modo padrão. Token expirado ou permissão revogada não causa fallback para a integração: reconecte pelo Admin e inicie uma nova auditoria. Login, consultas interativas e escrita usam o token do usuário em ambos os modos.

A política comum é aplicada no login, renovação, revalidação e worker. A configuração por usuário concede apenas capacidades privilegiadas admin/write; não amplia permissão VTEX. Sessões existentes recebem as capacidades padrão ao atualizar a lista ou entrar na conta. Não adicionar write antes de validar recurso e contrato de autorização.

## Docker

    docker compose --env-file .env -f infra/compose.yaml up --build -d
    docker compose --env-file .env -f infra/compose.yaml logs api worker

Banco em 127.0.0.1:5432, API em 127.0.0.1:8000. /health verifica processo; /ready verifica banco. Owner somente em migração/manutenção. Não usar down -v para reiniciar: remove dados.

## Túnel e Admin

Inicie o perfil tunnel e leia URL nos logs. Configure PUBLIC_URL e CORS_ORIGINS no .env, com origem exata do workspace e chrome-extension://ID_DA_EXTENSAO. Reinicie os serviços. Quick tunnels são temporários. Validar WebSocket antes de habilitar subscriptions no cliente.

No manifest substitua REPLACE_WITH_TUNNEL_HOST pelo host exato. Configure backendUrl e bridgeSecret nos settings privados do app. bridgeSecret coincide com BRIDGE_SECRET local e nunca vai ao React. Valide que os settings não são públicos antes do piloto.

    node "C:/Program Files/vtex/client/node_modules/yarn/bin/yarn.js" --cwd apps/vtex-admin/react --non-interactive --ignore-engines
    node "C:/Program Files/vtex/client/node_modules/yarn/bin/yarn.js" --cwd apps/vtex-admin/node --non-interactive --ignore-engines
    node apps/vtex-admin/scripts/prepare.mjs
    node apps/vtex-admin/react/node_modules/typescript/bin/tsc --project apps/vtex-admin/react/tsconfig.json --noEmit
    node apps/vtex-admin/node/node_modules/typescript/bin/tsc --project apps/vtex-admin/node/tsconfig.json --noEmit
    cd apps/vtex-admin
    vtex login hibrido
    vtex use catalogaidev
    vtex link

Os comandos VTEX acima são instruções: não foram usados para instalar/publicar o app. Abra /admin/app/catalog-ai no workspace. Vendor deve coincidir com o autorizado na conta.

O nome do workspace usa somente letras minúsculas e números. O app aparece na seção Products do Admin. O frontend Admin tem configuração TypeScript própria compatível com o compilador VTEX 3.9, Apollo 3.3.21 e GraphQL 15.8; não herda a configuração moderna da extensão.

Os comandos acima usam o Yarn 1 incluído no VTEX CLI instalado neste Windows. Use Yarn e yarn.lock nas pastas nativas react/node; mantenha pnpm no monorepo/extensão. Não alterne instalações pnpm e Yarn no mesmo node_modules. A preparação executa o compilador Tailwind diretamente com Node, sem invocar pnpm durante o lifecycle de Yarn. Um erro ENOENT em Yarn Cache identifica cache incompleto; repare somente o pacote indicado antes de reinstalar.

Execute a preparação explicitamente antes de vtex link e após mudanças na UI compartilhada: node apps/vtex-admin/scripts/prepare.mjs, a partir da raiz. Ela não é um lifecycle automático de instalação: o builder remoto deve consumir vendor e CSS já preparados. O builder React usa Node 16.20.2; postcss-load-config está fixado por resolutions em 4.0.2 para evitar uma dependência transitiva que exige Node 18.

Se o CLI não reconhecer settings, instale o plugin oficial e configure a URL na mesma conta/workspace:

    vtex plugins install @vtex/cli-plugin-settings
    vtex settings set hibrido.catalog-ai backendUrl https://SEU-TUNEL.trycloudflare.com

## Extensão e protocolos

O chat recebe mensagens automáticas quando uma auditoria da conta conclui, falha, finaliza parcialmente ou é cancelada. O worker grava o aviso na mesma transação do estado final, uma única vez por auditoria; falhas transitórias aguardando nova tentativa não geram aviso final. As mensagens ficam persistidas no histórico mesmo com o painel fechado e são consultadas a cada três segundos enquanto o chat está visível. Não são notificações do sistema operacional, emails ou mensagens externas; não há chamada adicional à IA. Resultados parciais são identificados explicitamente e os avisos não incluem detalhes brutos de erros ou credenciais.

Na conta conectada, o cartão do chat tem 400 px e somente as mensagens rolam internamente. Abaixo dele, Histórico de auditorias lista as 20 mais recentes do usuário conectado nessa conta, com data/hora no fuso do navegador, quantidade solicitada, tipo Catálogo e status. Carregar mais usa paginação por cursor. A primeira página atualiza a cada três segundos enquanto visível, sem perder páginas anteriores. Ao abrir uma auditoria, os detalhes mostram resultados completos, cobertura, falhas e evidências; Voltar preserva a lista e a rolagem. Usuários com review podem aprovar, rejeitar, ajustar em formulário e exportar CSV/JSON (mantendo a regra existente de exportar apontamentos aprovados/ajustados). Revisar não aplica mudanças na VTEX; não há controles de escrita nos detalhes da extensão.

GraphQL audits aceita summaryOnly:true para retornar somente metadados e progresso, sem snapshots ou evidências; o padrão false preserva clientes existentes. Respostas completas incluem productIds, productCount e kind=catalog. Não há migração de dados nesta alteração. Componentes de resultados/revisão/exportação são compartilhados com o dashboard; Chat compacto é exclusivo da extensão.

Execute pnpm build e carregue apps/browser-extension/dist em Chrome/Edge. Após mudanças, use Recarregar em chrome://extensions e recarregue abas Admin existentes para atualizar o content script. O app Admin usa vtex link quando desejado; não é necessário para conectar a extensão.

A extensão inicia com a lista de contas salvas. Adicionar conta expande o campo Conta; Conectar pelo Admin pede permissão de cookies e do host da conta e abre https://{conta}.myvtex.com/admin. A conexão conclui automaticamente após autenticação VTEX, sem app customizado, workspace, aprovação manual ou AppKey/AppToken. Contas desconectadas iniciam reconexão ao clicar. A mensagem de sucesso retorna à lista; escolha uma conta para abrir o agente. Trocar Conta volta à lista sem logout; Desconectar conta revoga a sessão e conserva o nome.

Os links e a rota do app usam /admin/app/catalog-ai. A lixeira no canto superior direito de cada conta (também disponível na tela do agente) revoga a conexão e remove o nome da lista salva da extensão. Isso não exclui catálogo, histórico ou dados da conta no backend. Falha ao revogar mantém a conta e exibe erro para tentar novamente.

A extensão seleciona localhost ou a URL pública conforme a seção de backend automático acima. O Admin continua usando backendUrl HTTPS pelo túnel; ambos devem chegar ao mesmo banco/API. VITE_VTEX_WORKSPACE permanece configurável no ambiente ou em apps/browser-extension/.env.local antes de pnpm build. Workspace padrão: catalogaidev; valor vazio usa o host da conta sem workspace. Hosts VTEX e cookies continuam como permissões opcionais solicitadas ao conectar. VITE_VTEX_WORKSPACE afeta apenas o link opcional para o dashboard, nunca o login. CORS deve incluir a origem da extensão e do Admin.

Tentativas por cookies duram dez minutos e exigem PKCE, aba e cookie store vinculados. Fechar o painel não cancela; fechar a aba cancela a tentativa pendente. Modo anônimo não é suportado. A extensão usa eventos de cookies/navegação e polling a cada dois segundos com painel aberto; o token VTEX nunca é persistido nela. Sessões anteriores são preservadas, mas tentativas antigas de handoff precisam ser reiniciadas. Builds antigos ainda usam os endpoints legados; não existe fallback automático.

Fechar o navegador conserva nomes das contas e remove sessões. Sair da VTEX no navegador não desconecta automaticamente a sessão própria, que continua sujeita a expiração, revogação e revalidação de permissões pelo backend. Atualizar lista confirma o estado; falhas de rede conservam o último estado conhecido e impedem abrir o agente até validar.

Validação manual do piloto: recarregue a extensão, adicione hibrido, aceite cookies e o host específico no prompt Chrome/Edge e faça login nativo se solicitado. Confirme POST /auth/extension/cookie/start e /complete nos logs locais (sem corpos ou tokens), sucesso na lista e auditoria somente de leitura. Não deve haver chamada a /_v/catalog-ai/session nem /admin/app/catalog-ai durante esse login. Testar SSO/MFA disponíveis e repetir no Edge; testes sintéticos não comprovam esses provedores reais.

Leitura externa exige ação explícita e activeTab. Se negada, invoque pela barra do navegador. Páginas protegidas não permitem widget. Content script não recebe tokens.

MCP: /mcp/. A2A: /a2a/. Usar Bearer de uma sessão própria. Clientes em scripts/mcp_client.py e scripts/a2a_client.py leem CATALOG_API_TOKEN do ambiente; não usar tokens em argumentos/URLs.

## Backup

Maintenance gera dump criptografado diário em backups e mantém sete. Não habilitar logging de headers HTTP. Backups podem conter dados excluídos até sua rotação expirar.

scripts/restore_backup.py exige banco vazio terminado em _restore e descriptografa em memória. Executar leitura e integridade após restaurar antes de trocar qualquer banco ativo.

Retenção padrão de auditorias e conversas: 90 dias. Diagnósticos têm retenção de 30 dias; logs operacionais do Compose usam rotação por capacidade, conforme seção abaixo.


## Diagnósticos estruturados e logs JSON

A API e o worker registram eventos selecionados em diagnostic_events, com RLS por tenant e permissões runtime somente SELECT/INSERT. Apenas usuários com admin explícito e revalidado podem consultar diagnosticEvents; permissões automáticas audit/review não permitem ler diagnósticos. A manutenção remove eventos após 30 dias e na exclusão da conta. Eles fazem parte dos backups criptografados; dados removidos podem permanecer até expirar a rotação de sete backups.

Cada evento contém IDs, estágio, resultado, tentativa, duração e códigos seguros; chamadas externas incluem provedor/operação, HTTP status, ID do provedor validado e uso de tokens quando conhecido. correlation_id usa o ID da auditoria, ou o X-Request-ID gerado pelo servidor quando ainda não existe auditoria. O ID da auditoria permite seguir enqueue, worker e retries. Nenhum corpo de requisição/resposta, prompt, conteúdo do catálogo, cookie, token ou mensagem bruta de exceção é persistido. Falhas históricas sem esses dados não podem ser reconstruídas.

A fila em memória comporta 1.000 eventos. Um writer separado grava em transações independentes, com no máximo duas conexões e timeouts curtos. Persistência indisponível ou fila cheia gera fallback JSON com ID do evento e original_event. Eventos são best-effort: uma queda abrupta pode perder eventos ainda na fila; desligamento aguarda até dois segundos. Uma falha de diagnóstico não muda estado, resultado ou política de retry da auditoria.

Logs de API, worker e manutenção saem em JSON para stdout/stderr. Logs HTTP de bibliotecas são suprimidos, queries/URLs não são registradas, e os erros inesperados incluem somente classe e localizações de frames sanitizadas. Eventos normais de polling/heartbeat não são registrados. O Compose usa logging local com 10 MB e cinco arquivos por serviço; esse limite é por capacidade e não garante 30 dias. LangSmith continua recebendo apenas métricas mínimas opcionais, não os eventos nem conteúdo do catálogo.

Consulta GraphQL (conta derivada da sessão, sem argumento tenant):

    query { diagnosticEvents(first: 50, productId: "539", severity: "error") }

Também aceita auditId, since/until (UTC ou offset explícito), errorCode e after. Retorna nodes, endCursor e hasNextPage, do mais recente para o mais antigo; máximo de 100 eventos por página. Cada chamada revalida admin. Use auditId para investigar um job completo e productId para acompanhar um produto. Códigos incluem authentication, permission_denied, timeout, network, rate_limit, provider_unavailable, invalid_output, evidence_rejected, budget_blocked e unexpected.

CLI (configure CATALOG_API_TOKEN no ambiente por canal local seguro; nunca como argumento):

    uv run --project services/backend python scripts/diagnostics.py --audit ID_DA_AUDITORIA --severity error
    uv run --project services/backend python scripts/diagnostics.py --product 539 --json --first 50

CATALOG_API_URL é opcional e usa http://127.0.0.1:8000 por padrão; endpoints remotos exigem HTTPS. Paginação usa --after com endCursor retornado no JSON. O CLI chama a mesma consulta GraphQL autenticada, não abre conexão owner nem ignora RLS. Para logs operacionais, use docker compose --env-file .env -f infra/compose.yaml logs api worker maintenance.

A migração 0004 cria a tabela e os grants restritos. Atualize os containers com docker compose --env-file .env -f infra/compose.yaml up -d --build api worker maintenance. Não é necessária alteração visual ou reinstalação do app Admin.


## Privacidade por usuário VTEX

Conversas, auditorias, resultados, revisões, exports, notificações, tarefas A2A e solicitações de escrita pertencem a conta + ID de usuário verificado pela VTEX. Não usamos um email ou userId informado pelo cliente para conceder acesso; alterações de email não mudam a chave de propriedade. Reconectar o mesmo usuário em outro navegador ou no Admin recupera somente seu próprio histórico. Administradores da aplicação também não podem ler auditorias ou conversas de outros usuários. Diagnósticos administrativos continuam account-wide e incluem apenas metadados sanitizados, nunca chat ou resultados completos.

A migração 0005 adiciona owner_user_id e RLS que exige tenant e usuário no papel catalog_app. O worker usa seu papel separado, com RLS por tenant, para processar jobs de diferentes autores. O contexto de usuário ausente nega acesso aos dados privados. O banco também bloqueia reatribuição de propriedade e mudança do tipo de registro pela API. Regras, perfis, snapshots de catálogo, caches técnicos e orçamento permanecem compartilhados por conta. O limite de um job ativo continua account-wide; o banco retorna apenas disponibilidade, sem expor IDs ou resultados de outra pessoa. Idempotência é por conta/usuário/chave.

Histórico legado é atribuído à identidade gravada pelo servidor ou à sessão/autor da auditoria. Revisões antigas ficam com o proprietário do job, mantendo o autor original da decisão. Dados sem autoria comprovável ficam invisíveis, sem atribuição ao próximo login. Solicitações antigas de escrita com autor incompatível ficam inacessíveis. O que já foi visto na época do histórico compartilhado não pode ser desfeito; backups anteriores expiram pela rotação existente de sete backups.

Atualização coordenada (não executar código antigo após a migração):

    docker compose --env-file .env -f infra/compose.yaml build api worker maintenance migrate
    docker compose --env-file .env -f infra/compose.yaml stop api worker maintenance
    docker compose --env-file .env -f infra/compose.yaml up -d api worker maintenance

O Compose aplica a migração antes de iniciar API/worker. A migração de privacidade é forward-only; para recuperação histórica, restaure backup em banco isolado e investigue antes de qualquer troca de ambiente. Não reinicie binários antigos como rollback.

Após atualizar, recarregue a extensão em chrome://extensions e reabra o painel. Builds antigos que não enviam a identidade esperada nas operações são recusados. A extensão mantém uma conexão por conta em cada perfil de navegador; para trocar a pessoa conectada na mesma conta, reconecte pelo login VTEX desejado. A sessão própria continua independente do logout VTEX no navegador. A troca explícita de identidade limpa chat, histórico, detalhes e respostas atrasadas. O Admin mantém a conta fixa e revalida a conexão ao retornar o foco à janela; prepare/relink o app se usado.


## Chat em linguagem natural

O chat aceita português e inglês para iniciar auditorias de cadastro, listar suas auditorias, consultar estado/resultados e explicar os apontamentos. Exemplos: “Pode analisar o produto 539?”, “Audit product 539”, “Has my latest audit finished?”, “Explique o aviso da categoria na minha última auditoria”. /auditar ID, /audit ID e /status UUID continuam disponíveis sem chamada ao roteador de IA. IDs de SKU não são tratados como IDs de produto; os SKUs vinculados são carregados pela auditoria do produto.

O modelo Groq retorna um intent estruturado de uma lista finita; Python valida argumentos e chama os serviços autorizados. Não há SQL, shell, URL arbitrária nem ferramentas livres. Não há aprovação, exportação, administração ou escrita pelo texto do chat; essas operações continuam nas ações estruturadas. Perguntas sobre vendas, conversão, desempenho comercial, preços, estoque e imagens são respondidas como capacidades ainda indisponíveis, sem iniciar silenciosamente uma auditoria de catálogo. IDs ausentes/ambíguos exigem esclarecimento.

O contexto selecionado inclui até dez registros recentes do próprio usuário na conta, com orçamento de 8.000 caracteres de histórico. Contexto e campos de catálogo são dados não confiáveis. Resultados são carregados via autorização por proprietário e compactados para até 20 apontamentos, sem snapshots integrais; evidências e textos são limitados, com indicação de omissões. Esse contexto privado selecionado é enviado à Groq para interpretar a pergunta e selecionar explicações. O modelo não gera números, causas comerciais ou correções novas: escolhe IDs de apontamentos e foco; Python apresenta status, progresso, contagens, significados e evidências existentes. Referências inválidas e falhas na explicação caem no resumo determinístico.

A API agora usa GROQ_API_KEY/GROQ_MODEL somente no backend, além do worker. Não adicionar segredos ao build React/extensão. As chamadas usam a mesma reserva/contabilização mensal por conta e semáforo de concorrência por processo da auditoria; consumo sem confirmação mantém a reserva. Cada turno admite no máximo duas chamadas de modelo, com 15 segundos por chamada e deadline assíncrono de processamento de 45 segundos. Os diagnósticos registram chat_interpret/chat_explain, modelo, versão, duração, uso e códigos seguros, sem corpos, prompts, mensagens ou respostas brutas. Tracing de conteúdo fica desativado.

sendMessage mantém message e aceita clientMessageId UUID opcional. O cliente atualizado envia UUID estável nas tentativas da mesma mensagem. O registro privado de conversa guarda estado e lease de 60 segundos, intent validado/versionado e resultado da operação. Chamadas duplicadas não iniciam outro job; a chave de idempotência usa o ID persistido do turno. Turnos abandonados podem ser retomados após expirar o lease, com limite total de chamadas preservado. O histórico expõe apenas campos de exibição, estado, clientMessageId e retryAfter quando pendente; nunca hash, plano interno ou lease_owner. A interface oferece Tentar novamente em falha de rede e Retomar solicitação para turnos pendentes expirados. Uma auditoria já gravada continua confirmada mesmo se sua resposta se perder.

O layout de 400 px, polling e isolamento por conta + usuário permanecem. Após build, recarregue a extensão; prepare/relink o Admin se usado. Não é necessária migração adicional: turnos usam os registros conversation já privados. Clientes antigos continuam compatíveis, mas só os novos enviam idempotência explícita para o envio do chat.

Validação opcional do modelo real, exclusivamente com seis mensagens sintéticas fixas e banco catalog_ai_test em loopback:

    uv run --project services/backend python scripts/evaluate_chat.py --live

Defina DATABASE_URL para o banco isolado e GROQ_API_KEY por canal local seguro. Esse script não consulta históricos nem catálogo reais; não é medição de precisão do piloto nem dataset humano revisado.
