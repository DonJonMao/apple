"""4.17 M01 and W02 frozen history through the 4.18 service and real Chromium UI.

Run from the candidate repository root. The --before checkout must contain
the original uncommitted 4.17 implementation. All databases are temporary.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

CUTOFF = "2026-11-29T23:59:59+08:00"


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def describe(report):
    payload = json.dumps(report, sort_keys=True, ensure_ascii=False).encode()
    observation = report["multi_period"].get("observation_summary") or {}
    raw = report["markdown"].encode()
    return {"id": report["report_id"], "version": report["version"], "period": report["period"],
            "reading": report["reading_view"]["version"], "observation": observation.get("version"),
            "cutoff_time": report["cutoff_time"], "bytes": len(raw), "sha256": sha(raw),
            "projection_sha256": sha(payload)}


def stage(root, work, out, phase):
    sys.path[:0] = [str(root / "src"), str(root), str(root / "tools")]
    import monthly_report_v3_browser as web
    from playwright.sync_api import sync_playwright

    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import REPORT_VERSION, create_report, load_report
    from tests.monthly_report_v3_fixture import seed_monthly_v3

    db = work / ".local/healthzip.sqlite3"

    def snapshot():
        with closing(Repository(db)) as repo:
            frozen = repo.rows("SELECT object_id,payload_json FROM report_content_object ORDER BY object_id")
            digest = sha(repr([tuple(r) for r in frozen]).encode())
        return {**web.ledger(db), "frozen_objects_sha256": digest}

    own = out / phase
    own.mkdir()
    data = {"scope": "isolated synthetic M01, no selected plan, Shanghai calendar",
            "service": REPORT_VERSION, "reports": {}, "views": []}
    if phase == "before":
        assert REPORT_VERSION == "joint-period-report-4.17.0"
        assert not db.exists()
        with closing(Repository(db)) as repo:
            seed = seed_monthly_v3(repo, "M01", with_plan=False)
            for period, cutoff in (("month", seed["analysis"]["cutoff_time"]), ("week", CUTOFF)):
                started = perf_counter()
                signed = create_report(repo, {**seed["analysis"], "cutoff_time": cutoff}, period=period,
                                       report_month="2026-11" if period == "month" else None)
                elapsed = perf_counter() - started
                saved = load_report(repo, signed["report_id"])
                assert saved["markdown"] == signed["markdown"]
                data["reports"][period] = describe(saved)
                data.setdefault("generation_seconds", {})[period] = elapsed
                (own / (period + ".md")).write_bytes(saved["markdown"].encode())
        assert data["reports"]["week"]["observation"] is None
        assert data["reports"]["month"]["observation"] == "observation-reading-3"
        data["ledger_before"] = snapshot()
    else:
        original = json.loads((out / "before/receipt.json").read_text())
        data["ledger_before"] = snapshot()
        assert data["ledger_before"] == original["ledger_after"]
        with closing(Repository(db)) as repo:
            for period, expected in original["reports"].items():
                elapsed = []
                for _ in range(31):
                    started = perf_counter()
                    saved = load_report(repo, expected["id"])
                    elapsed.append(perf_counter() - started)
                    assert describe(saved) == expected
                assert saved["markdown"].encode() == (out / "before" / (period + ".md")).read_bytes()
                data["reports"][period] = describe(saved)
                data.setdefault("service_reopens", {})[period] = {
                    "first_s": elapsed[0], "warm_s": elapsed[1:], "hot_p95_s": sorted(elapsed[1:])[28],
                    "same_projection": True, "same_markdown": True}
    assert data["ledger_before"]["joint_period_report"] == 2
    assert snapshot() == data["ledger_before"]
    script = web.wrapper(work, cutoff="2026-12-05T17:00:00+08:00")
    with sync_playwright() as p, web.isolated_app(root, work, script=script) as base:
        browser = web.browser_launch(p)
        data["chromium"] = browser.version
        for period, expected in data["reports"].items():
            identity = expected["id"]
            for width, height in ((390, 844), (1440, 900)):
                prefix = f"{period}-{width}"
                context, page, errors = web.connect_page(browser, base, width=width)
                try:
                    page.set_viewport_size({"width": width, "height": height})
                    started = perf_counter()
                    page.goto(base + "/?workspace=review&report=" + identity)
                    selector = page.locator(f'[data-hz-report-id="{identity}"]').first
                    selector.wait_for(state="attached", timeout=60000)
                    for control in ["返回当前周期复盘", "下载这份复盘", *(["查看其余发现"] if period == "week" else [])]:
                        page.get_by_role("button", name=control, exact=True).wait_for()
                    web.settled(page)
                    page.evaluate("()=>document.fonts.ready")
                    seconds = perf_counter() - started
                    page.screenshot(path=own / (prefix + ".png"))
                    page_text = page.get_by_test_id("stMain").inner_text()
                    (own / (prefix + ".txt")).write_text(page_text, encoding="utf-8")
                    body = (out / "before" / (period + ".md")).read_bytes()
                    download = web.download_report(page, body.decode(), own / (prefix + ".md"))
                    assert download["sha256"] == expected["sha256"] and download["bytes"] == expected["bytes"]
                    page.reload()
                    selector.wait_for(state="attached", timeout=60000)
                    web.settled(page)
                    calls = int(page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls"))
                    assert not calls and not errors and data["ledger_before"] == snapshot()
                    data["views"].append({"period": period, "id": identity, "width": width, "height": height,
                                          "direct_navigation_s": seconds, "reloaded_id_match": True,
                                          "download": download, "model_attempts": calls, "errors": errors})
                except Exception:
                    page.screenshot(path=own / (prefix + "-failure.png"))
                    (own / (prefix + "-failure.txt")).write_text(page.get_by_test_id("stMain").inner_text())
                    raise
                finally:
                    context.close()
        browser.close()
    data["ledger_after"] = snapshot()
    assert data["ledger_before"] == data["ledger_after"]
    save(own / "receipt.json", data)
    print(phase, data["service"], "verified", len(data["views"]), "downloads", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", default=Path(".local/repair418/base417"), type=Path)
    parser.add_argument("--candidate", default=Path.cwd(), type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--phase", choices=("before", "after"))
    args = parser.parse_args()
    if args.phase:
        stage(args.before if args.phase == "before" else args.candidate, Path.cwd(), args.output, args.phase)
        return
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HEALTHZIP_", "OPENAI_", "PYTHONPATH"))}
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1"
    with TemporaryDirectory() as directory:
        for phase in ("before", "after"):
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--before", str(args.before.resolve()),
                            "--candidate", str(args.candidate.resolve()), "--output", str(out),
                            "--phase", phase], cwd=directory, env=env, check=True)
    old, new = [json.loads((out / phase / "receipt.json").read_text()) for phase in ("before", "after")]
    assert old["reports"] == new["reports"] and old["ledger_before"] == new["ledger_after"]
    # Compare complete rendered text independently of viewport styling.
    text_hashes = {}
    for path in sorted((out / "before").glob("*.txt")):
        assert path.read_bytes() == (out / "after" / path.name).read_bytes()
        text_hashes[path.name] = sha(path.read_bytes())
    save(out / "receipt.json", {"rendered_text_sha256": text_hashes,
                                "original_service": old["service"], "reader_service": new["service"],
                                "reports": new["reports"], "stable_ledger": new["ledger_after"],
                                "all_frozen_objects_unchanged": True, "all_downloads_exact": True,
                                "browser_downloads": len(old["views"]) + len(new["views"]),
                                "service_reopens_after": sum(1 + len(r["warm_s"]) for r in new["service_reopens"].values()),
                                "browser_model_attempts": 0, "synthetic_only": True})


if __name__ == "__main__":
    main()
