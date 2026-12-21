"""Measurement review addresses come from the current merged evidence."""
from contextlib import closing
from unittest.mock import patch

import pytest

from healthzip.db.apple_workouts import resolve_energy
from healthzip.db.repository import Repository
from healthzip.ui import settings_page
from tests.integration.test_apple_bridges import facts, send


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("change", [{"energy": 490}, {"duration": 45}, {}])
def test_pending_settings_opens_the_projected_workout(tmp_path, reverse, change):
    db = tmp_path / "runner.db"
    rows = [{}, dict(sync=None, **change)]
    send(db, *(rows[::-1] if reverse else rows))
    with closing(Repository(db)) as repo, patch.object(settings_page, "st") as ui:
        row, = facts(repo, 1)
        settings_page._pending_energy_link(repo, "Asia/Shanghai")
        assert ui.button.called == bool(change)
        if not change:
            return
        assert ui.button.call_args.kwargs["args"] == (row["local_date"], (str(db), row["id"]))
        if review := row["energy_review"]:
            choice = next(v["key"] for v in review["variants"] if v["raw"] == "490")
            resolve_energy(repo, row["id"], review["token"], choice)
            ui.reset_mock()
            settings_page._pending_energy_link(repo, "Asia/Shanghai")
            assert not ui.button.called and facts(repo, 1)[0]["energy_kcal"] == 490
