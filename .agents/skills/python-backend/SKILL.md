---
name: python-backend
description: Implement Python services, persistence and protocol adapters for VTEX Catalog AI.
---

Services own authorization. Enter database(tenant) for catalog data and test with runtime PostgreSQL roles. Central authentication tables are intentionally outside catalog RLS and must not be exposed generically. Use explicit transactions, idempotency, bounded outbound requests and migrations. Owner credentials belong only to migration/maintenance. Test isolation, concurrency and recovery against PostgreSQL, not SQLite.
