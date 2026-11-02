---
name: architecture-review
description: Review account isolation, safe changes and integration regressions in this project.
---

Trace requests through transport, service, authorization, database and worker. Check fixed Admin account versus extension-selected connection, tenant checkpoints, stale UI, session expiry and permission revalidation. For writes inspect exact confirmation, current-value comparison, idempotency and timeout recovery. VTEX has no proven atomic compare-and-swap here: disclose the external-edit race. Distinguish simulated checks from real VTEX validation.
