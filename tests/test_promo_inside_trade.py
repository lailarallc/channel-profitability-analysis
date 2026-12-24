"""A billback inside the trade allowance is never added to trade (platform ruling 20261223-2316).

No database: the query text is checked here. The platform's
tests/test_consumer_claims_filter.py runs the same filter on Postgres.
"""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _refresh():
    spec = importlib.util.spec_from_file_location("refresh_data", ROOT / "scripts" / "refresh_data.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_deductions_by_type_and_by_quarter_leave_them_out(monkeypatch):
    mod, sent = _refresh(), []
    monkeypatch.setattr(mod, "run_sql", lambda sql: sent.append(sql) or "")
    mod.fetch_deductions()
    mod.fetch_quarterly_data()
    reads = [s for s in sent if "fd.deduction_amount" in s]
    assert len(reads) == 2
    for sql in reads:
        assert "{" not in sql
        halves = re.split(r"UNION ALL", sql)
        assert len(halves) == 2 and all(mod.NOT_INSIDE_TRADE in h for h in halves)
    assert "(to_jsonb(a) ->> 'inside_trade_allowance') = 'true'" in mod.NOT_INSIDE_TRADE
