# VTEX Catalog AI

Auditor local de catálogo VTEX com evidências, revisão humana, dashboard Admin, extensão, GraphQL, MCP e A2A.

## Início

Requisitos: Python 3.12, uv, Node 22, pnpm e Docker Desktop funcionando.

1. Execute python scripts/setup.py para gerar .env, sem sobrescrever configurações.
2. Configure Groq e as capacidades por usuário VTEX em .env. Login e auditorias usam o token do usuário; AppKey/AppToken são opcionais. Veja [operação local](docs/operations.md).
3. Execute docker compose --env-file .env -f infra/compose.yaml up --build -d.
4. Execute pnpm install --frozen-lockfile e pnpm build.
5. Carregue apps/browser-extension/dist como extensão descompactada.
6. Prepare o Admin e configure o túnel conforme a documentação.

A chave fornecida foi salva somente no .env local. Nenhuma credencial real está nos arquivos de configuração de exemplo.

## Verificações

    uv sync --project services/backend --frozen
    uv run --project services/backend ruff check services/backend
    uv run --project services/backend mypy --config-file services/backend/pyproject.toml services/backend/src/catalog_ai
    uv run --project services/backend pytest services/backend/tests
    pnpm typecheck
    pnpm test
    pnpm build
    pnpm exec playwright install chromium
    pnpm test:e2e

Testes PostgreSQL exigem banco de testes migrado e TEST_DATABASE_URL. Nunca apontar testes para dados do piloto. Veja [validação](docs/validation.md).

Sem credenciais VTEX não há atalho de autenticação. Escrita fica desativada por padrão. Fixtures sintéticas não equivalem a avaliação humana.
