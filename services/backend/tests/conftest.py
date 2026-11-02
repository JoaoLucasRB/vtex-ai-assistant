import os

# Must run before importing the application and its SQLAlchemy engine.
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import asyncio
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import pytest


@pytest.fixture
def actors():
    from test_postgres import make_session

    from catalog_ai.db import uid

    return make_session("test-" + uid()[:8]), make_session("test-" + uid()[:8])


@pytest.fixture(autouse=True)
def worker_runtime_database(monkeypatch):
    """Exercise worker paths with its actual runtime role, never the API role."""
    url = os.environ.get("TEST_WORKER_DATABASE_URL")
    if not url:
        yield
        return
    from contextlib import contextmanager

    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    from catalog_ai import worker

    engine = create_engine(url)
    factory = sessionmaker(engine, expire_on_commit=False)

    @contextmanager
    def runtime_database(tenant=None):
        with factory.begin() as db:
            if tenant:
                db.execute(
                    text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": tenant}
                )
            yield db

    monkeypatch.setattr(worker, "database", runtime_database)
    yield
    engine.dispose()
