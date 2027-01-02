"""refresh_data.py signs in with DATABASE_URL only, never through `flyctl postgres connect` (which signs in as
the administrator).

psycopg2 and the prod guard's listener are stubbed: no database is opened, and only pytest is needed.
"""
import datetime
import importlib.util
import subprocess
import sys
import types
from decimal import Decimal
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import prod_guard  # noqa: E402

OWN = "postgresql://own_reader@localhost:5432/cinderhaven"


class Conn:
    description = [("q",), ("channel",), ("revenue",), ("missing",)]
    readonly = False

    def set_session(self, readonly):
        self.readonly = readonly

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql):
        assert self.readonly

    def fetchall(self):
        return [(datetime.date(2024, 1, 1), "Walmart", Decimal("1.50"), None)]


@pytest.fixture
def refresh(monkeypatch):
    monkeypatch.delenv("ALLOW_PROD_DB", raising=False)
    monkeypatch.setattr(prod_guard, "_listener", lambda port: "postgres")
    for name in ("run", "Popen"):  # against a script that calls flyctl, a real one would reach production
        monkeypatch.setattr(subprocess, name, lambda *a, **kw: pytest.fail("ran a program"))
    spec = importlib.util.spec_from_file_location("refresh_data", SCRIPTS / "refresh_data.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.dsns = []
    fake = types.SimpleNamespace(connect=lambda dsn: mod.dsns.append(dsn) or Conn(), Error=RuntimeError)
    monkeypatch.setitem(sys.modules, "psycopg2", fake)
    monkeypatch.setenv("DATABASE_URL", OWN)
    return mod


def test_it_signs_in_once_as_the_projects_own_login(refresh):
    row = {"q": "2024-01-01", "channel": "Walmart", "revenue": "1.50", "missing": ""}
    assert refresh.query("select 1") == [row]
    assert refresh.query("select 1") == [row]
    assert refresh.dsns == [OWN]


def test_without_a_url_it_stops_and_guesses_no_login(refresh, monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(SystemExit, match="no login is guessed"):
        refresh.fetch_deductions()
    assert refresh.dsns == []


def test_it_refuses_a_fly_tunnel_unless_told_production(refresh, monkeypatch):
    monkeypatch.setattr(prod_guard, "_listener", lambda port: "flyctl")
    with pytest.raises(SystemExit, match="tunnel to production"):
        refresh.query("select 1")
    assert refresh.dsns == []
    monkeypatch.setenv("ALLOW_PROD_DB", "1")
    refresh.query("select 1")
    assert refresh.dsns == [OWN]


def test_a_failed_login_never_prints_the_password(refresh, monkeypatch):
    fake_pw = "s3cr%zz"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:" + fake_pw + "@localhost:5432/db")

    def boom(dsn):
        raise RuntimeError(f'invalid percent-encoded token: "{fake_pw}"')
    monkeypatch.setattr(sys.modules["psycopg2"], "connect", boom)
    with pytest.raises(SystemExit) as e:
        refresh.query("select 1")
    assert "could not connect" in str(e.value) and "s3cr" not in str(e.value)
