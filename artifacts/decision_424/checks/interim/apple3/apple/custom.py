"""Validate the custom period control through actual Streamlit widgets in a temporary workdir."""

import json
import os
import tempfile
from datetime import date
from pathlib import Path

from replay import OUT, Repository, archive, import_apple_zip
from streamlit.testing.v1 import AppTest

root = Path.cwd()
results = {}
with tempfile.TemporaryDirectory() as tmp:
    temp = Path(tmp)
    os.chdir(temp)
    db = temp / ".local" / "healthzip.sqlite3"
    repo = Repository(db)
    result = import_apple_zip(archive(temp, "a.zip"), repo)
    results["first_available"] = repo.one("SELECT min(available_at) FROM source_revision")[0]
    repo.close()
    for section in ["weight", "activity", "sleep"]:
        app = AppTest.from_file(str(root / "app.py"), default_timeout=25)
        app.session_state["database_path"] = str(db)
        app.query_params["workspace"] = section
        app.run()
        assert not app.exception
        app.radio(key="body_period").set_value("自定义").run()

        def show():
            assert not app.exception
            return {
                k: [
                    (v.label, v.value) if k == "metric" else v.value
                    for v in getattr(app, k)
                    if k != "markdown" or "<" not in v.value
                ]
                for k in ["metric", "caption", "info", "warning", "error", "markdown"]
            }

        d = app.date_input(key="body_custom_dates")
        d.set_value((date(2026, 12, 12), date(2026, 12, 13))).run()
        app.checkbox(key="body_use_custom_dates").check().run()
        results[section] = {
            "custom": show(),
            "dates": list(map(str, app.date_input(key="body_custom_dates").value)),
        }
        app.radio(key="body_period").set_value("本月").run()
        results[section]["month"] = show()
        print(
            section,
            results[section]["custom"]["metric"],
            results[section]["custom"]["info"],
            results[section]["month"]["metric"],
            flush=True,
        )
        (OUT / "custom.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    os.chdir(root)
