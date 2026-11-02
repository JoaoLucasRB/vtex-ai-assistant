import json
import logging
import os
import threading
import time
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, text

from catalog_ai import diagnostics as d
from catalog_ai.db import DiagnosticEvent, database, now
from catalog_ai.diagnostic_service import diagnostic_events
from catalog_ai.main import create_app

SECRET = "catalog-and-token-secret-never-log"


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "authentication"),
        (403, "permission_denied"),
        (429, "rate_limit"),
        (500, "provider_unavailable"),
        (503, "provider_unavailable"),
        (400, "unexpected"),
    ],
)
def test_error_classifier_never_uses_provider_messages(status, code):
    request = httpx.Request("POST", "https://example.test/?token=" + SECRET)
    exc = httpx.HTTPStatusError(SECRET, request=request, response=httpx.Response(status))
    assert d.classify(exc) == (code, status)


@pytest.mark.parametrize(
    "exc,code",
    [
        (httpx.ReadTimeout(SECRET), "timeout"),
        (httpx.ConnectError(SECRET), "network"),
        (ValueError(SECRET), "unexpected"),
    ],
)
def test_transport_error_codes(exc, code):
    assert d.classify(exc)[0] == code


def test_allowlist_rejects_payloads_and_untrusted_ids():
    for values in (
        {"body": SECRET},
        {"provider_request_id": SECRET},
        {"request_id": SECRET},
        {"event": SECRET},
        {"product_id": SECRET},
        {"tokens": -1},
    ):
        with pytest.raises(ValidationError):
            d.Event.model_validate(
                {"event": "external_call", "stage": "ai", "outcome": "failure", **values}
            )
    assert d.provider_id("req_123") == "req_123"
    assert d.provider_id("Bearer " + SECRET) is None


def test_json_formatter_drops_messages_arguments_and_exception_details():
    try:
        raise RuntimeError(SECRET)
    except RuntimeError:
        import sys

        record = logging.LogRecord(
            "test", logging.ERROR, __file__, 1, "%s " + SECRET, (SECRET,), sys.exc_info()
        )
    output = d.SafeFormatter().format(record)
    assert SECRET not in output
    parsed = json.loads(output)
    assert parsed["exception_class"] == "RuntimeError"
    assert "frames" in parsed


async def test_external_call_preserves_original_error_and_records_safe_metadata():
    with patch("catalog_ai.diagnostics.emit") as emit:
        original = httpx.ReadTimeout(SECRET)
        with pytest.raises(httpx.ReadTimeout) as exc:
            async with d.external_call("groq", "ai_analyze", model="openai/gpt-oss-120b"):
                raise original
        assert exc.value is original
        assert emit.call_args.kwargs["error_code"] == "timeout"
        assert SECRET not in str(emit.call_args)
        async with d.external_call("vtex", "catalog_probe") as metadata:
            metadata["http_status"] = 403
        assert emit.call_args.kwargs["error_code"] == "permission_denied"


def test_saturated_queue_falls_back_without_blocking():
    writer = d.Writer()
    writer.thread = type("Thread", (), {"is_alive": lambda self: True})()
    for _ in range(1000):
        writer.events.put_nowait(d.Event(event="job_started", stage="worker", outcome="success"))
    with patch.object(d, "writer", writer), patch.object(d, "json_log") as log:
        with d.scope(tenant_id="test-tenant", audit_id=str(uuid4())):
            start = time.monotonic()
            d.emit("job_started")
            assert time.monotonic() - start < 0.1
        assert log.call_args.args[0].event == "queue_overflow"


def test_database_failure_falls_back_without_credentials():
    writer = d.Writer()
    event = d.Event(event="job_started", stage="worker", outcome="success", tenant_id="test-tenant")
    writer.events.put(event)
    writer.stop.set()
    with (
        patch.object(writer, "persist", side_effect=RuntimeError(SECRET)),
        patch.object(d, "json_log") as log,
    ):
        writer.run()
    assert writer.events.unfinished_tasks == 0
    assert log.call_args.args[0].event == "persistence_failed"
    assert SECRET not in str(log.call_args)


def test_shutdown_wait_is_bounded():
    writer = d.Writer()
    release = threading.Event()
    writer.thread = threading.Thread(target=lambda: release.wait(5), daemon=True)
    writer.thread.start()
    start = time.monotonic()
    writer.close()
    assert time.monotonic() - start < 2.5
    release.set()
    writer.thread.join()


def test_unverified_events_stay_out_of_database():
    with patch.object(d.writer.events, "put_nowait") as put, patch.object(d, "json_log") as log:
        with d.scope(tenant_id=None):
            d.emit("request_failed", stage="auth", outcome="failure", error_code="authentication")
        put.assert_not_called()
        assert log.call_args.args[0].tenant_id is None


pg = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required")


@pg
def test_rls_append_only_and_independent_writer_transaction(actors):
    a, b = actors
    event = d.Event(event="job_started", stage="worker", outcome="success", tenant_id=a["account"])
    writer = d.Writer()
    writer.start()
    try:
        # Independent persistence survives a rolled-back business transaction.
        with pytest.raises(ValueError), database(a["account"], a.get("userId", "test-user")):
            writer.persist(event)
            raise ValueError()
        with database(a["account"], a.get("userId", "test-user")) as db:
            assert db.get(DiagnosticEvent, str(event.id)) is not None
        with database(b["account"], b.get("userId", "test-user")) as db:
            assert db.get(DiagnosticEvent, str(event.id)) is None
        with database() as db:
            assert db.get(DiagnosticEvent, str(event.id)) is None
        for command in (
            "UPDATE diagnostic_events SET severity=severity",
            "DELETE FROM diagnostic_events",
        ):
            with pytest.raises(Exception), database(a["account"], a.get("userId", "test-user")) as db:
                db.execute(text(command))
        with pytest.raises(Exception), database(b["account"], b.get("userId", "test-user")) as db:
            db.add(
                DiagnosticEvent(
                    id=str(uuid4()),
                    tenant_id=a["account"],
                    created_at=now(),
                    severity="info",
                    data={},
                )
            )
    finally:
        writer.close()


@pg
async def test_admin_query_stable_pagination_filters_and_privilege_revocation(actors):
    a, b = actors
    job = str(uuid4())
    stamp = now()
    ids = sorted([str(uuid4()) for _ in range(3)], reverse=True)
    for identifier in ids:
        event = d.Event(
            id=identifier,
            created_at=stamp,
            tenant_id=a["account"],
            audit_id=job,
            product_id="539",
            event="external_call",
            stage="ai",
            outcome="failure",
            severity="error",
            error_code="timeout",
        )
        with database(a["account"], a.get("userId", "test-user")) as db:
            db.add(
                DiagnosticEvent(
                    id=identifier,
                    tenant_id=a["account"],
                    audit_id=job,
                    product_id="539",
                    created_at=stamp,
                    severity="error",
                    error_code="timeout",
                    data=event.model_dump(mode="json"),
                )
            )
    with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "admin"])):
        first = await diagnostic_events(
            a["accessToken"], audit_id=job, first=2, severity="error", error_code="timeout"
        )
        assert [v["id"] for v in first["nodes"]] == ids[:2] and first["hasNextPage"]
        second = await diagnostic_events(
            a["accessToken"], after=first["endCursor"], first=2, audit_id=job
        )
        assert [v["id"] for v in second["nodes"]] == ids[2:]
        assert (await diagnostic_events(b["accessToken"], audit_id=job))["nodes"] == []
        for kwargs in ({"first": 101}, {"after": SECRET}, {"since": stamp.replace(tzinfo=None)}):
            with pytest.raises(Exception):
                await diagnostic_events(a["accessToken"], **kwargs)
    with patch(
        "catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit", "review"])
    ):
        with pytest.raises(Exception) as error:
            await diagnostic_events(a["accessToken"])
        assert error.value.status_code == 403


@pg
def test_graphql_request_ids_and_sanitized_errors(actors):
    a, _ = actors
    with TestClient(create_app()) as client:
        response = client.get("/ready", headers={"X-Request-ID": SECRET})
        assert response.status_code == 200
        assert str(uuid4()) != response.headers["X-Request-ID"] != SECRET
        with patch(
            "catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit", "review"])
        ):
            response = client.post(
                "/graphql",
                json={"query": "{ diagnosticEvents }"},
                headers={"Authorization": "Bearer " + a["accessToken"]},
            )
            assert response.json().get("errors")
        with patch("catalog_ai.services.product", AsyncMock(side_effect=RuntimeError(SECRET))):
            response = client.post("/graphql", json={"query": '{ product(id:"539") }'})
            assert SECRET not in response.text


def test_cli_does_not_echo_remote_errors_or_tokens(monkeypatch, capsys):
    from catalog_ai.diagnostic_cli import main

    monkeypatch.setenv("CATALOG_API_TOKEN", SECRET)
    with patch(
        "catalog_ai.diagnostic_cli.httpx.post",
        return_value=httpx.Response(200, json={"errors": [{"message": SECRET}]}),
    ):
        assert main([]) == 1
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


@pg
def test_worker_role_has_tenant_scoped_append_only_diagnostics(actors):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    url = os.environ.get("TEST_WORKER_DATABASE_URL")
    if not url:
        pytest.skip("worker test role required")
    a, b = actors
    engine = create_engine(url)
    try:
        with Session(engine) as db, db.begin():
            assert (
                db.execute(
                    text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user")
                ).scalar()
                is False
            )
            db.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": a["account"]}
            )
            event = d.Event(
                tenant_id=a["account"], event="job_started", stage="worker", outcome="success"
            )
            db.add(
                DiagnosticEvent(
                    id=str(event.id),
                    tenant_id=a["account"],
                    created_at=event.created_at,
                    severity="info",
                    data=event.model_dump(mode="json"),
                )
            )
        with Session(engine) as db, db.begin():
            db.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": b["account"]}
            )
            assert db.get(DiagnosticEvent, str(event.id)) is None
        with pytest.raises(Exception), Session(engine) as db, db.begin():
            db.execute(text("DELETE FROM diagnostic_events"))
    finally:
        engine.dispose()


@pg
def test_thirty_day_retention_preserves_recent_events_and_jobs(actors):
    import psycopg

    from catalog_ai.db import Tenant
    from catalog_ai.maintenance import cleanup_diagnostics

    a, _ = actors
    identifiers = []
    for days in (31, 1):
        event = d.Event(
            tenant_id=a["account"],
            event="job_started",
            stage="worker",
            outcome="success",
            created_at=now() - timedelta(days=days),
        )
        with database(a["account"], a.get("userId", "test-user")) as db:
            db.add(
                DiagnosticEvent(
                    id=str(event.id),
                    tenant_id=a["account"],
                    created_at=event.created_at,
                    severity="info",
                    data=event.model_dump(mode="json"),
                )
            )
        identifiers.append(str(event.id))
    owner_url = os.environ.get("MIGRATION_DATABASE_URL", "").replace(
        "postgresql+psycopg://", "postgresql://"
    )
    if not owner_url.endswith("/catalog_ai_test"):
        pytest.skip("isolated owner URL required")
    with psycopg.connect(owner_url) as conn:
        cleanup_diagnostics(conn)
    with database(a["account"], a.get("userId", "test-user")) as db:
        assert db.get(DiagnosticEvent, identifiers[0]) is None
        assert db.get(DiagnosticEvent, identifiers[1]) is not None
        assert db.get(Tenant, a["account"]) is not None


@pg
def test_tenant_deletion_includes_diagnostics_and_backup_is_still_encrypted(
    actors, monkeypatch, tmp_path
):
    import subprocess

    from cryptography.fernet import Fernet

    from catalog_ai.db import Tenant
    from catalog_ai.maintenance import run

    owner_url = os.environ.get("MIGRATION_DATABASE_URL", "")
    if not owner_url.endswith("/catalog_ai_test"):
        pytest.skip("isolated owner URL required")
    a, _ = actors
    event = d.Event(tenant_id=a["account"], event="job_started", stage="worker", outcome="success")
    with database(a["account"], a.get("userId", "test-user")) as db:
        db.get(Tenant, a["account"]).config = {"deletion_requested": True}
        db.add(
            DiagnosticEvent(
                id=str(event.id),
                tenant_id=a["account"],
                created_at=now(),
                severity="info",
                data=event.model_dump(mode="json"),
            )
        )
    key = Fernet.generate_key()
    monkeypatch.setenv("BACKUP_KEY", key.decode())
    monkeypatch.setenv("BACKUP_DIRECTORY", str(tmp_path))
    with patch(
        "catalog_ai.maintenance.subprocess.run",
        return_value=subprocess.CompletedProcess([], 0, stdout=b"synthetic-private-dump"),
    ):
        run()
    with database() as db:
        assert db.get(Tenant, a["account"]) is None
    dump = next(tmp_path.glob("*.dump.fernet")).read_bytes()
    assert b"synthetic-private-dump" not in dump
    assert Fernet(key).decrypt(dump) == b"synthetic-private-dump"


@pg
def test_successful_queue_flush_persists_correlated_events(actors):
    a, _ = actors
    writer = d.Writer()
    writer.start()
    job, request = str(uuid4()), str(uuid4())
    try:
        with (
            patch.object(d, "writer", writer),
            d.scope(
                tenant_id=a["account"],
                audit_id=job,
                request_id=request,
                attempt=2,
                product_id="539",
            ),
        ):
            d.emit("job_recovered")
            d.emit("external_call", stage="ai", provider="groq", operation="ai_analyze")
        writer.close()
        with database(a["account"], a.get("userId", "test-user")) as db:
            rows = list(db.scalars(select(DiagnosticEvent).where(DiagnosticEvent.audit_id == job)))
            assert len(rows) == 2
            assert all(
                row.request_id == request and row.data["attempt"] == 2 and row.product_id == "539"
                for row in rows
            )
    finally:
        writer.close()


@pytest.mark.parametrize("mode", ["invalid_output", "rejected_evidence"])
async def test_ai_validation_emits_metadata_without_model_content(mode):
    from types import SimpleNamespace

    from catalog_ai.ai import analyze
    from catalog_ai.config import settings
    from catalog_ai.domain import AIFindings, Evidence, Finding, Nature, Product

    parsed = AIFindings(
        findings=[
            Finding(
                rule="test",
                area="editorial",
                product_id="539",
                field="name",
                nature=Nature.POSSIBLE,
                severity="baixa",
                problem=SECRET,
                evidence=[Evidence(field="name", value=SECRET)],
            )
        ]
    )
    result = {
        "raw": SimpleNamespace(
            usage_metadata={"total_tokens": 12}, response_metadata={"id": "req_safe123"}
        ),
        "parsed": None if mode == "invalid_output" else parsed,
        "parsing_error": RuntimeError(SECRET) if mode == "invalid_output" else None,
    }
    model = AsyncMock()
    model.ainvoke.return_value = result
    with (
        patch("catalog_ai.ai.ChatGroq") as factory,
        patch("catalog_ai.ai.emit") as emit,
        patch.object(settings(), "groq_api_key", "synthetic-key"),
    ):
        factory.return_value.with_structured_output.return_value = model
        output = await analyze(Product(id="539", name="Synthetic"))
        assert output["partial"] is True
        assert output["reason"] == (
            "saida_invalida" if mode == "invalid_output" else "evidencias_rejeitadas"
        )
        assert emit.call_args.kwargs["error_code"] == (
            "invalid_output" if mode == "invalid_output" else "evidence_rejected"
        )
        assert SECRET not in str(emit.call_args)


@pg
@pytest.mark.parametrize("attempt_number,expected", [(1, "queued"), (3, "failed")])
async def test_worker_failure_event_is_emitted_after_state_commit_without_changing_retries(
    actors, attempt_number, expected
):
    import asyncio

    from catalog_ai import worker
    from catalog_ai.db import Job, uid
    from catalog_ai.services import start_audit

    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit"])):
        job = await start_audit(a["accessToken"], ["539"], uid())
    owner = uuid4()
    with database(a["account"], a.get("userId", "test-user")) as db:
        row = db.get(Job, job["id"])
        row.attempts = attempt_number
        row.lease_owner = str(owner)
        row.state = "running"
    captured = []

    def capture(event, **fields):
        if event in ("job_retry", "job_finished"):
            with database(a["account"], a.get("userId", "test-user")) as db:
                assert db.get(Job, job["id"]).state == expected
            captured.append((event, fields, d.audit_id.get()))

    with (
        patch("catalog_ai.worker.uuid.uuid4", return_value=owner),
        patch(
            "catalog_ai.worker.claim",
            side_effect=[{"tenant_id": a["account"], "id": job["id"]}, asyncio.CancelledError()],
        ),
        patch("catalog_ai.worker.process", AsyncMock(side_effect=httpx.ReadTimeout(SECRET))),
        patch("catalog_ai.worker.emit", side_effect=capture),
    ):
        with pytest.raises(asyncio.CancelledError):
            await worker.run_loop()
    assert captured[0][0] == ("job_retry" if expected == "queued" else "job_finished")
    assert captured[0][1]["error_code"] == "timeout"
    assert captured[0][2] == job["id"]
    assert SECRET not in str(captured)


def test_cli_success_uses_environment_session_and_validates_returned_events(monkeypatch, capsys):
    import base64

    from catalog_ai.diagnostic_cli import main

    monkeypatch.setenv("CATALOG_API_TOKEN", SECRET)
    monkeypatch.setenv("CATALOG_API_URL", "http://127.0.0.1:8000")
    event = d.Event(tenant_id="test-tenant", event="job_started", stage="worker", outcome="success")
    cursor = base64.b64encode(
        json.dumps([event.created_at.isoformat(), str(event.id)]).encode()
    ).decode()
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://127.0.0.1:8000/graphql"),
        json={
            "data": {
                "diagnosticEvents": {
                    "nodes": [event.model_dump(mode="json")],
                    "endCursor": cursor,
                    "hasNextPage": False,
                }
            }
        },
    )
    with patch("catalog_ai.diagnostic_cli.httpx.post", return_value=response) as request:
        assert main(["--json", "--first", "1"]) == 0
        assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer " + SECRET
    captured = capsys.readouterr()
    assert json.loads(captured.out)["nodes"][0]["id"] == str(event.id)
    assert SECRET not in captured.out + captured.err


@pg
async def test_synthetic_provider_failure_is_queryable_by_audit_and_product(actors):
    import groq

    from catalog_ai import worker
    from catalog_ai.config import settings
    from catalog_ai.domain import Product
    from catalog_ai.services import start_audit

    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit"])):
        job = await start_audit(a["accessToken"], ["539"], str(uuid4()))
    from catalog_ai.db import Job

    with database(a["account"], a.get("userId", "test-user")) as db:
        db.get(Job, job["id"]).attempts = 3
    response = httpx.Response(400, request=httpx.Request("POST", "https://api.groq.com/synthetic"))
    error = groq.BadRequestError(
        SECRET,
        response=response,
        body={
            "error": {
                "code": "json_validate_failed",
                "message": SECRET,
                "failed_generation": SECRET,
            }
        },
    )
    model = AsyncMock()
    model.ainvoke.side_effect = error
    writer = d.Writer()
    writer.start()
    try:
        with (
            patch.object(d, "writer", writer),
            patch.object(settings(), "groq_api_key", "synthetic-key"),
            patch.object(settings(), "database_url", os.environ["TEST_WORKER_DATABASE_URL"]),
            patch("catalog_ai.ai.ChatGroq") as factory,
            d.scope(tenant_id=a["account"], audit_id=job["id"], product_id="539", attempt=3),
        ):
            factory.return_value.with_structured_output.return_value = model
            state = await worker.audit_product(
                a["account"], job["id"], Product(id="539", name="Synthetic"), None, []
            )
            assert state["ai"]["partial"] is True
        writer.close()
        with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "admin"])):
            page = await diagnostic_events(
                a["accessToken"], audit_id=job["id"], product_id="539", error_code="invalid_output"
            )
        calls = [event for event in page["nodes"] if event["event"] == "external_call"]
        assert len(calls) == 1
        assert calls[0]["http_status"] == 400 and calls[0]["provider"] == "groq"
        assert calls[0]["attempt"] == 3 and calls[0]["correlation_id"] == job["id"]
        assert SECRET not in json.dumps(page)
    finally:
        writer.close()
