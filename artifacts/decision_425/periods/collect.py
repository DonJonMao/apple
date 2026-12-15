"""Copy synthetic report originals and selected frozen fields. Never copy a database."""

import hashlib
import json
import shutil
import sys
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def copy_result(source, target):
    data = read(source / "result.json")
    assert data["read_only"] and not data["errors"]
    target.mkdir(parents=True)
    save(target / "result.json", data)
    for photo in source.glob("*.png"):
        if photo.stem in {
            "first",
            "point1",
            "point5",
            "order",
            "boundary0",
            "boundary1",
            "boundary2",
            "selected",
            "aligned",
            "aligned-facts",
            "last",
            "choice",
        }:
            shutil.copyfile(photo, target / photo.name)
    assert (source / "download.md").read_bytes() == (source / "reopened.md").read_bytes()
    if data["entry"] == "menu":
        shutil.copyfile(source / "download.md", target / "generated.md")


def collect(root, dest):
    for ref, name in (("base", "base"), ("candidate", "candidate"), ("release", "final")):
        out = dest / name
        for case in sorted(root.glob(ref + "[1-5]/*")):
            if not (case / "raw.json").is_file():
                continue
            folder = out / case.name
            folder.mkdir(parents=True)
            save(folder / "raw.json", read(case / "raw.json"))
            for doc in case.glob("*.md"):
                j = read(doc.with_suffix(".json"))
                assert j["sha256"] == hashlib.sha256(doc.read_bytes()).hexdigest()
                s = j["summary"]
                (scope,) = s["graph"]["scopes"]
                index = dict(
                    report=j["report"],
                    sha256=j["sha256"],
                    period=s["period"],
                    coverage=s["coverage"],
                    brief=s["brief"],
                    titles=scope["titles"],
                    guide=scope["guide"],
                    order=scope.get("order"),
                    highlight=scope.get("highlight"),
                    latest_tied_refs=scope.get("latest_tied_refs"),
                    rows=scope["rows"],
                    marks={
                        uid: {
                            k: m.get(k)
                            for k in (
                                "date",
                                "exercise",
                                "set_position",
                                "load",
                                "value",
                                "revision",
                                "local_time",
                                "occurred_at",
                                "session_id",
                                "exercise_position",
                                "missing",
                                "comparison_eligible",
                            )
                        }
                        for uid, m in s["graph"]["marks"].items()
                    },
                    links=[link for link in j["links"] if not link.get("observation_role")],
                )
                shutil.copyfile(doc, folder / doc.name)
                save(folder / (doc.stem + ".json"), index)
        for path in sorted((root / "shots" / (ref + "-zh")).glob("*/*/result.json")):
            copy_result(path.parent, out / path.parent.parent.name / path.parent.name)
        if name != "final":
            for path in sorted((root / "shots" / ("renew-" + name)).glob("*/*/result.json")):
                copy_result(
                    path.parent, out / path.parent.parent.name / ("reopen-" + path.parent.name)
                )


if __name__ == "__main__":
    collect(Path(sys.argv[1]), Path(sys.argv[2]))
