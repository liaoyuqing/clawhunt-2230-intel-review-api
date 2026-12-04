import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
TEST_SCHEMA = os.environ.get("TEST_DB_SCHEMA", "intel_api_test")

# app.config requires DATABASE_URL at import time; the test suite never uses it
# for the session engine because conftest binds the prepared engine directly.
os.environ.setdefault("DATABASE_URL", TEST_DATABASE_URL or "sqlite+pysqlite:///:memory:")
os.environ.setdefault("LINK_PROBE_MODE", "rule")

from app.db import use_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402


def _admin_engine(url: str):
    return create_engine(url, future=True, isolation_level="AUTOCOMMIT")


@pytest.fixture(scope="session")
def engine():
    if TEST_DATABASE_URL:
        admin = _admin_engine(TEST_DATABASE_URL)
        with admin.connect() as conn:
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS %s" % TEST_SCHEMA))
        admin.dispose()
        eng = create_engine(
            TEST_DATABASE_URL,
            future=True,
            pool_pre_ping=False,
            connect_args={"options": "-csearch_path=%s" % TEST_SCHEMA},
        )
    else:
        eng = create_engine(
            "sqlite+pysqlite:///:memory:",
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()
    if TEST_DATABASE_URL:
        admin = _admin_engine(TEST_DATABASE_URL)
        with admin.connect() as conn:
            conn.execute(text("DROP SCHEMA IF EXISTS %s CASCADE" % TEST_SCHEMA))
        admin.dispose()


@pytest.fixture(autouse=True)
def clean_tables(engine):
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
    yield


@pytest.fixture
def db(engine):
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    session = factory()
    yield session
    session.close()


@pytest.fixture
def client(engine):
    use_engine(engine)
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def is_postgres(engine) -> bool:
    return engine.dialect.name == "postgresql"
