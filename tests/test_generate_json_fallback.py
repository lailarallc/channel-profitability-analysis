"""generate_json.py's live read: the POSTGRES_PASSWORD fallback does not hand
the password to psycopg2, and a failed connect or query says why before it
falls back to the snapshot.

No database is touched: prod_guard's listener lookup and psycopg2 are stubbed,
so this runs in CI where only pytest is installed.
"""

import importlib.util
import pathlib
import sys
import types

import pytest

SCRIPTS = pathlib.Path(__file__).parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import prod_guard  # noqa: E402


@pytest.fixture
def gen(monkeypatch):
    monkeypatch.delenv("ALLOW_PROD_DB", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    # A local, non-Fly listener: the guard lets it through.
    monkeypatch.setattr(prod_guard, "_listener", lambda port: "postgres")
    spec = importlib.util.spec_from_file_location("generate_json", SCRIPTS / "generate_json.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._HAS_PG = True
    return mod


def test_password_fallback_does_not_pass_the_password(gen, monkeypatch):
    # Backed out pending the owner's call (DECISIONS 2026-12-11).
    calls = []
    gen.psycopg2 = types.SimpleNamespace(connect=lambda *a, **kw: calls.append((a, kw)) or "conn")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only")
    assert gen._pg_connect() == "conn"
    assert calls == [(("postgresql://postgres@localhost:5432/cinderhaven",), {})]


def test_connect_failure_is_reported_not_swallowed(gen, monkeypatch, capsys):
    def boom(*a, **kw):
        raise RuntimeError("password authentication failed for user \"postgres\"")
    gen.psycopg2 = types.SimpleNamespace(connect=boom)
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only")
    assert gen._pg_connect() is None
    err = capsys.readouterr().err
    assert "connect failed" in err and "RuntimeError" in err


def test_dsn_parse_error_does_not_leak_the_password(gen, monkeypatch, capsys):
    # libpq quotes the bad URI token, which here is the password itself.
    # Built from parts so the secret scanner doesn't read it as a real DSN.
    fake_pw = "s3cr%zz"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:" + fake_pw + "@localhost:5432/db")

    def boom(*a, **kw):
        raise RuntimeError('invalid dsn: invalid percent-encoded token: "s3cr%zz"\nsecond line')
    gen.psycopg2 = types.SimpleNamespace(connect=boom)
    assert gen._pg_connect() is None
    err = capsys.readouterr().err
    assert "connect failed" in err, err
    assert "s3cr" not in err, err
    assert "second line" not in err, err


def test_env_password_echoed_in_error_is_masked(gen, monkeypatch, capsys):
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only")
    gen._warn_fallback("connect", RuntimeError("bad value test-only in conninfo"))
    err = capsys.readouterr().err
    assert "test-only" not in err and "***" in err, err


def test_empty_error_message_prints_class_only(gen, capsys):
    gen._warn_fallback("query", KeyError())
    assert "(KeyError)" in capsys.readouterr().err


def test_query_failure_is_reported_and_falls_back(gen, monkeypatch, capsys):
    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql):
            raise RuntimeError("relation \"public_marts.fct_promotions\" does not exist")

    class Conn:
        closed = False

        def cursor(self, **kw):
            return Cur()

        def close(self):
            Conn.closed = True

    gen.psycopg2 = types.SimpleNamespace(
        connect=lambda *a, **kw: Conn(),
        extras=types.SimpleNamespace(RealDictCursor=object),
    )
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only")
    assert gen.fetch_live_channel_data() == (None, None)
    assert "query failed" in capsys.readouterr().err
    assert Conn.closed
