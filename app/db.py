from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def create_db_engine(url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
    return create_engine(url, **kwargs)


def use_engine(engine: Engine) -> None:
    """Bind the process to a prepared engine (tests and workers)."""
    global _engine, _session_factory
    _engine = engine
    _session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def init_engine(url: str | None = None) -> Engine:
    if _engine is None:
        use_engine(create_db_engine(url or get_settings().database_url))
    return _engine  # type: ignore[return-value]


def get_engine() -> Engine:
    return init_engine()


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        init_engine()
    return _session_factory  # type: ignore[return-value]


def get_session() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def reset_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
