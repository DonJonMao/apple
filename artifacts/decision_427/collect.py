"""Copy browser downloads verbatim. Keep just the compact original rows needed for review."""

import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path


def load(p):
    return json.loads(p.read_text())


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


pairs = [
    ("baseline", "week"),
    ("baseline", "month"),
    ("one_higher", "week"),
    ("m01", "month"),
    ("break", "week"),
    ("plateau_easier", "month"),
    ("plateau_harder_stable", "month"),
    ("step", "month"),
    ("step_plateau", "month"),
    ("step_rebound", "month"),
    ("incline_prior", "month"),
    ("two_prior", "month"),
    ("back", "month"),
    ("squat", "week"),
]

if __name__ == "__main__":
    h = Path(sys.argv[1]).resolve()
    dest = Path(__file__).parent
    evidence = dest / "evidence"
    archive = load(h / "archived-rc.json")
    seen = {x["id"]: x for x in archive}
    browsers = [load(path) for path in sorted((h / "legacy").glob("*.json"))]
    assert len(archive) == 27 and len(browsers) == 20
    assert all(seen[x["id"]]["sha256"] == x["sha256"] and not x["errors"] for x in browsers)
    write(evidence / "compatibility.json", dict(originals=archive, browser=browsers))
    write(evidence / "timing.json", load(h / "timing-rc.json"))
    for side, web, base in [("old", "old", "old"), ("new", "final", "signed")]:
        docs = {}
        for case, period in pairs:
            held = case in ("back", "squat")
            src = (
                h / ("challenge-before" if side == "old" else "hold-release") / case
                if held
                else h / base / case
            )
            app = (
                h
                / "web"
                / (("held-old" if side == "old" else "held-release") if held else web)
                / case
                / (period + "-390")
            )
            if side == "new" and case == "break":
                src = h / "rc-signed" / case
                app = h / "web" / "rc" / case / (period + "-390")
            log = load(app / "result.json")
            assert not log["errors"] and log["overflow"] <= 1
            data = (app / "download.md").read_bytes()
            assert (
                data == (src / (period + ".md")).read_bytes() == (app / "reopened.md").read_bytes()
            )
            assert sha256(data).hexdigest() == log["download"]["sha256"]
            path = dest / "reports" / side
            path.mkdir(parents=True, exist_ok=True)
            (path / (case + "-" + period + ".md")).write_bytes(data)
            summary = load(src / (period + "-summary.json"))
            if held:
                entry = dest / "web" / side / case / (period + "-390")
                entry.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(app / "first.png", entry / "first.png")
                write(entry / "result.json", log)
            if held or case == "baseline":
                raw = load(src / "raw.json")
                marks = summary["graph"]["marks"]
                assert set(marks) <= raw.keys()
                write(path / (case + "-sets.json"), {k: v for k, v in raw.items() if v["ended_at"]})
            docs[case + "-" + period] = dict(
                id=log["id"],
                sha256=log["download"]["sha256"],
                bytes=len(data),
                brief=summary["brief"],
                title=summary["graph"]["scopes"][0]["titles"][
                    "last" if period == "week" else "month"
                ],
            )
        write(dest / "reports" / side / "index.json", docs)
    controlled = {}
    for name in ["squat", "back", "shifted", "renamed"]:
        case = h / "hold-rc" / name
        period = "month" if name == "back" else "week"
        log = load(h / "web/held-rc" / name / (period + "-390") / "result.json")
        assert log["overflow"] <= 1 and not log["errors"]
        controlled[name] = dict(
            inputs=load(case / "input.json"),
            reading=load(case / (period + ".json")),
            download=log["download"],
            first=log["initial"][:550],
        )
    assert controlled["back"]["first"].count("坐姿绳索划船各组持平") == 1
    write(evidence / "holdouts.json", controlled)
