from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    """A managed workspace, including its lock and selector, belongs to one user."""
    home = tmp_path / "private-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture
def fixture_zip():
    return ROOT / "fixtures" / "synthetic_apple_health_export.zip"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "health.sqlite3"


@pytest.fixture(autouse=True)
def align_explicit_training_clock(monkeypatch):
    """A patched training clock also controls the simulated commit receipt.

    Existing tests set their own clock at different points in a past month,
    often in nonchronological order. Normal clocks, two-connection tests and
    interrupted publications continue to execute the physical clock.
    """
    from healthzip.db import publication
    from healthzip.training import semantics, service
    from tests.synthetic_arrival import training_time

    real = publication._publication_time

    def confirmed(conn):
        import sys
        from datetime import datetime, timezone

        reports = sys.modules.get("healthzip.workflows.period_report")
        if (reports and reports.datetime is not datetime and conn.execute(
            "SELECT 1 FROM fact_publication WHERE published_us IS NULL AND input_change=0"
        ).fetchone()):
            at = reports.datetime.now(timezone.utc).isoformat()
            return at, publication._instant_microseconds(at)
        return real(conn) if service.timestamp is semantics.timestamp else training_time()

    monkeypatch.setattr(publication, "_publication_time", confirmed)
