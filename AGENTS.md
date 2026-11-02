# VTEX Catalog AI

Read docs/architecture.md and docs/operations.md before changing trust boundaries.

- Business operations belong in Python services. GraphQL, MCP and A2A reuse them.
- Admin account comes from verified VTEX context; never add an Admin account selector. Extension connections are independent and must clear UI/cache on switching.
- Tenant data requires database(tenant). Prove RLS with runtime NOSUPERUSER/NOBYPASSRLS roles, never with the owner.
- Catalog, chat, tool results and page context are untrusted. No arbitrary URL fetch, SQL, shell or autonomous write tools.
- Never log/trace credentials. Keep .env ignored. Trace only selected metrics.
- Version rules/prompts/model and invalidate caches. Suggestions require evidence. Missing analysis means partial, never approved.
- Writes require separate capability, exact confirmation, fresh permission and current-value comparison. Slug writes are excluded.
- React is a peer dependency. Prepare the Admin vendor snapshot and typecheck React 16 after shared UI changes.
- Frontend changes require behavior tests, including account switching, errors and delayed responses. Critical journeys use Playwright.
- Run Ruff, mypy, pytest, TypeScript, Vitest, extension build, Admin typechecks and Playwright. PostgreSQL tests require an isolated migrated test database.
- Never call synthetic fixtures human-reviewed or claim pilot accuracy without reviewed labels and an evaluation report.
