# Arquitetura e decisões

Auditorias modulares usam o contrato v2 por produto/tipo, descrito em [product-audits.md](product-audits.md). A autorização de catálogo não concede acesso a OMS/preços/logística; dados sensíveis salvos são revalidados por domínio e proprietário. A migração 0006 adiciona agendamento/observações privados e metadados de validação de fonte. Conversão sem fonte de relatórios permanece indisponível; rentabilidade/feedback/página têm cobertura explícita, sem promover ausência de dados a aprovação.

Cinco frentes: completude, especificações, consistência, editorial e SEO do cadastro. Interface pt-BR. Sem AWS.

## Processos e confiança

App VTEX IO no workspace; API, worker, PostgreSQL e manutenção locais. Somente a API é exposta por túnel HTTPS. Groq e LangSmith são externos.

Adaptador Node assina conta, usuário, token, timestamp, audiência e nonce. Backend valida assinatura/replay e confirma identidade e acesso ao catálogo com o token do usuário. Token VTEX é criptografado com Fernet. Tokens próprios são aleatórios e armazenados por hash; no fluxo Admin, não enviar o token VTEX à extensão; no login por cookies, somente o service worker o manuseia temporariamente. Nunca enviá-lo ao modelo.

A validação de credencial usa POST /api/vtexid/credential/validate com token no corpo JSON, nunca na URL. Node e Python exigem authStatus=Success, id confirmado, account igual à conta atual, audience=admin e tokenType=user antes de conceder sessão/capacidades. O campo id retornado é normalizado para userId somente na sessão da aplicação.

A leitura usa probe real com token do usuário. Após identidade Admin e leitura de catálogo verificadas, a política compartilhada concede read, audit e review automaticamente em qualquer conta. Somente admin e write dependem de concessão explícita server-side. Escrita exige resposta License Manager reconhecida estritamente. Recurso e formato exatos precisam ser comprovados em hibrido; respostas desconhecidas negam acesso.

Login não exige AppKey/AppToken. Auditorias usam o token do usuário por padrão, inclusive no worker. Credenciais de integração permanecem opcionais e só são usadas nas leituras do worker com background_auth=integration na configuração server-side da conta. A autorização do solicitante continua obrigatória e revalidada em ambos os modos. Uma rejeição VTEX nunca promove a chamada para credenciais de integração. Não é necessário cadastrar conta ou ID de usuário para auditar, revisar e exportar; os tenants são provisionados após validação. Revisar registra decisões da aplicação e não altera o catálogo VTEX.

## Contas e dados

Extensão: um novo login prefere localhost após uma prova de prontidão sem credenciais e usa a origem HTTPS pública fixada no build como alternativa. Apenas essas origens entram no manifest. A URL escolhida fica presa à tentativa PKCE e à conexão em storage.session; tokens e requisições autenticadas nunca são migrados automaticamente entre backends. Redirecionamentos HTTP de autenticação são recusados. A indisponibilidade de uma sessão não dispara descoberta de outro servidor nem encerra a sessão como se fosse logout.

Admin usa useRuntime e exige coincidência com a conta verificada; sem seletor. Extensão usa conexões independentes e lê exclusivamente o cookie Admin da conta durante uma tentativa explícita. Mudar de aba não muda conta. Divergências exigem ação explícita. Componentes são remontados por conta + usuário verificado; chamadas da extensão incluem conta e usuário esperados para detectar trocas concorrentes.

A extensão inicia na lista de contas. chrome.storage.local contém somente nomes e última conta usada; tokens e tentativas PKCE ficam em chrome.storage.session, ambos restritos a contextos confiáveis. Reiniciar o navegador mantém nomes, mas exige reconexão. Uma indisponibilidade de rede conserva o último estado conhecido e bloqueia entrada no agente até validar a sessão.

Login da extensão por cookies: /auth/extension/cookie/start cria tentativa PKCE por conta de dez minutos. O service worker abre https://{account}.myvtex.com/admin, vincula aba e cookie store e consulta somente VtexIdclientAutCookie após permissão opcional cookies + host exato. O token existe apenas em memória durante o envio a /auth/extension/cookie/complete; painel, content script e storages da extensão nunca o recebem. O backend deriva o ID do usuário da validação VTEX, exige conta/audiência admin/tipo user e testa acesso real ao catálogo sem promover para credenciais de integração. Após validação externa, lock + segunda checagem de PKCE/prazo/uso único impedem criação concorrente de sessões. O token fica criptografado apenas no backend para worker e revalidação. Remover o cookie do navegador não revoga automaticamente a sessão da aplicação; expiração e permissões continuam sendo verificadas no servidor.

O campo flow nas tentativas distingue cookie e admin. Endpoints de aprovação/troca antigos recusam flow=cookie. App Admin e builds antigos mantêm a ponte assinada; a extensão nova não possui fallback ou handoff. O content script contém apenas o widget e é registrado dinamicamente nos hosts autorizados, sem permissão permanente para todos os hosts VTEX. CORS não é prova de identidade. Erros de validação de payload não refletem dados recebidos.

Tabelas centrais: tenants, sessions, link_codes, nonces. Domínio: jobs e records, com kinds para snapshots, perfis, reviews, conversas, consumo, cache, A2A e escrita. Evoluir os payloads de cada kind com validação e migração quando necessário.

RLS em jobs, records e checkpoints. catalog_app/catalog_worker são NOSUPERUSER e NOBYPASSRLS. Autenticação faz lookup por hash e não expõe consultas genéricas. claim_job é SECURITY DEFINER, retorna somente ID/tenant e pode ser executada apenas pelo worker.

## Execução e IA

SKIP LOCKED, lease de 90 segundos, heartbeat de 15 segundos, três tentativas totais. Cancelamento entre etapas. Checkpoints têm thread_id com tenant. Falhas não viram aprovação; cobertura limitada e análise parcial aparecem na UI.

Reservar tokens antes da inferência. Falhas sem uso confirmado mantêm reserva. Cache considera snapshot, perfil, prompt e modelo. Duplicidade de SEO é limitada ao conjunto conhecido; não implica varredura completa da loja.

Correções de IA são extratos literais dos dados; textos sem suporte viram confirmação. Essa restrição reduz risco e capacidade de reescrita. Medir a utilidade no piloto.

## Interfaces

Schema GraphQL pertence ao Python; snapshot gera tipos TS. JSON scalars têm interfaces de domínio adicionais. Subscriptions graphql-transport-ws; polling de três segundos é o transporte padrão da UI até validar o caminho real.

MCP usa SDK oficial 1.x. A2A usa SDK oficial 0.3.x, protocolo 0.3.0 fixado; não alegar A2A 1.0. Todos reutilizam serviços autorizados. Chat inicial: /auditar e /status, sem aprovação/escrita por texto.

UI é copiada para o builder VTEX com prepare, sem empacotar React. React 16 no Admin e 18 na extensão são verificados separadamente.

## Escrita

Campos: Name, Description, Title e MetaTagDescription. Slug somente exportável. Exigir review, preview, capacidade write, confirmação exata, flag de ambiente e permissão VTEX revalidada.

Não há compare-and-swap comprovado na API usada. O lock serializa nossas chamadas, mas não impede edição externa entre GET e PUT. Manter escrita desativada até validar essa limitação em produtos de teste. Não foi feita escrita real automaticamente.


## Diagnósticos e logs

Diagnostic_events é um armazenamento append-only de eventos sanitizados com tenant RLS forçado; runtime recebe apenas INSERT/SELECT. A consulta GraphQL exige admin revalidado e nunca aceita tenant do cliente. IDs de auditoria correlacionam API, worker e retries; X-Request-ID é gerado pelo servidor. Eventos sem tenant verificado são somente JSON operacional. O writer em fila limitada usa transações/conexões independentes; falhas não alteram operações e caem em JSON seguro. Não há corpos, credenciais ou mensagens brutas de exceção. Logs operacionais ficam separados dos resultados e dos eventos de diagnóstico. Retenção diagnóstica de 30 dias, exclusão por tenant e backup criptografado seguem manutenção; logs Docker têm rotação por capacidade de 10 MB × 5 arquivos.

## Propriedade privada da atividade

Jobs e records privados (conversation/review/a2a/write) têm owner_user_id. A API entra em database(conta, usuario_verificado), com RLS por tenant e proprietário; contexto de usuário ausente falha fechado. O worker usa papel separado com RLS por tenant, sem expor esse privilégio a transportes públicos. Notificações usam o proprietário persistido do job, não uma sessão de acesso ainda válida. Diagnósticos admin são somente metadados por tenant; não concedem leitura do conteúdo de auditorias de outros usuários. Caches de catálogo, perfis e consumo permanecem por conta; dados do usuário nunca entram nos caches compartilhados. tenant_has_active_job retorna somente um booleano sob advisory lock para preservar a quota account-wide. Idempotência inclui usuário. A migração 0005 atribui dados legados por identidade/sessão comprovada e oculta registros sem proprietário; implantação requer parada coordenada dos consumidores antigos.


## Orquestração de chat

chat_service gerencia turnos privados com UUID do cliente, lease/fencing e idempotência de job derivada do registro. chat_ai usa schemas finitos com todos os campos de roteamento exigidos; modelo não tem ferramentas executáveis. Os serviços Python continuam autorizando conta, proprietário e capacidades. Referências a produtos precisam existir no texto atual ou no contexto estruturado verificado do próprio usuário. Contexto por turno: dez registros/8.000 caracteres; resultado compactado, sem snapshots integrais. Explicações selecionam apontamentos existentes e são renderizadas por Python, com referências verificadas e sem novas métricas ou causas inventadas. token_budget é compartilhado por API e worker, preservando consumo por tenant e reservas conservadoras. Groq recebe contexto privado selecionado conforme solicitação; logs/traces não recebem conteúdo de conversa. Turnos limitam duas chamadas, deadline de 45 s e recuperação com lease de 60 s; ações estruturadas de revisão/escrita permanecem fora do texto livre.
