"""Independent assertions derived from the synthetic records and calendar."""

import json
import re
import sys
from pathlib import Path


def luminance(rgb):
    channels = [int(channel) / 255 for channel in re.findall("[0-9]+", rgb)[:3]]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
    return sum(a * b for a, b in zip(linear, [0.2126, 0.7152, 0.0722]))


def ratio(a, b):
    x, y = sorted([luminance(a), luminance(b)])
    return round((y + 0.05) / (x + 0.05), 3)


def verify(root):
    states = {}
    for folder in ["run1", "stagger1", "charts"]:
        res = json.loads((root / folder / "results.json").read_text())
        assert not res["errors"] and not res["blocked"]
        for row in res["states"]:
            states[row["label"]] = row["counts"]

    def txt(path):
        return (root / (path + ".txt")).read_text()

    home = txt("stagger1/02-home")
    direct = txt("stagger1/05-via-home")
    via = txt("stagger1/04-via-body")
    weight = txt("stagger1/06-weight")
    series = json.loads((root / "charts/chart.json").read_text())
    sport = txt("run1/04-sports-overview")
    c = {
        "06_overview": "64.0 bpm" in home and "80.6 kg" in home and "Z 主手表" in home,
        "06_detail": bool(re.search(r"64(?:\.0)? bpm", direct))
        and all(s in direct for s in ["65.0 bpm", "60.0 bpm", "Z 主手表", "5 天"]),
        "06_body": bool(re.search(r"64(?:\.0)? bpm", via))
        and "本周截至" in via
        and "65.0 bpm" in via,
        "06_weight": "80.6 kg" in weight
        and "80.4 kg" in weight
        and "平均" in weight
        and "最近一次体重" in weight,
        "08_workouts": "本周已记录 2 次运动，共 75 分钟" in sport and "没有可用于" not in sport,
        "08_duplicate": "此前已导入，未重复写入" in txt("run1/03-sports-duplicate"),
        "08_unsupported": "读取 1 条，暂不支持 1 条，未新增" in txt("run1/15-unsupported"),
        "08_week": "75.0 分钟" in txt("run1/06-sports-week")
        and "121.0 分钟" in txt("run1/05-sports-workouts"),
        "08_sync": [states[k]["health_sample"] for k in ["07-body-in", "16-sync-1", "16-sync-2"]]
        == [85, 86, 86],
        "08_batch": states["02-sports-in"] == states["03-sports-duplicate"]
        and states["02-sports-in"]["workout"] == 3,
    }
    ratios = {}
    for scheme, arr in series.items():
        bg = arr[0]["bg"]
        assert bg.startswith("rgb("), bg
        ratios[scheme] = {it["sel"]: ratio(it["fill"], bg) for it in arr[3:6]}
        c["09_" + scheme] = (
            min(ratios[scheme][k] for k in [".xtick text", ".ytick text"]) >= 4.5
            and ratios[scheme][".point"] >= 3
        )
    modes = json.loads((root / "modes/modes.json").read_text())
    c["06_reload"] = "64.0 bpm · 5 天" in txt("modes/reload")
    c["06_manual"] = all("91.0 bpm" in txt("modes/" + name) for name in ("other", "reload-other"))
    c["06_month_back"] = "本月截至当前" in txt("modes/month-card") and "2026-12-01" in txt(
        "modes/month-back"
    )
    c["06_revision"] = "已变化" in txt("modes/source-removed") and "91.0 bpm" not in txt(
        "modes/source-removed"
    )
    c["06_timezone"] = "America/Los_Angeles" in txt(
        "modes/timezone-card"
    ) and "91.0 bpm · 1 天" in txt("modes/timezone-card")
    c["06_read_only"] = all(
        not st["analysis_run"] and not st["workflow_run"] for st in modes["states"].values()
    )
    colors = modes["colors"]
    c["09_data"] = all(
        colors[k]["data"] == colors["system-light"]["data"]
        for k in (
            "manual-dark",
            "manual-light",
            "solid",
            "contrast",
            "forced",
            "no-filter",
            "system-dark",
        )
    )
    c["09_modes"] = all(colors[k]["glass"] == "none" for k in ("solid", "contrast", "no-filter"))
    c["09_hover"] = all(
        min(colors[k]["contrast"]["hover"]) >= 4.5 for k in ("system-light", "system-dark")
    )
    c["09_delta"] = colors["delta"]["contrast"]["delta"] >= 4.5
    c["09_all"] = all(
        "contrast" in x
        and min(x["contrast"]["labels"]) >= 4.5
        and min(x["contrast"]["marks"]) >= 3
        and x["dimensions"][0] >= x["dimensions"][1]
        for x in colors.values()
    )
    flow = json.loads((root / "C/receipt.json").read_text())
    c["C_initial"] = [v[1] for v in flow["initial"]] == [8, 9, 9] and [
        v[2] for v in flow["initial"]
    ] == [None, 0, 2]
    c["C_revision"] = [v["revision"] for v in flow["rows"]] == [3, 2, 2] and all(
        v["set_uuid"] == orig[0]
        and v["ended_at"] == orig[4]
        and v["completion_state"] == "completed"
        and v["load_unit"] == "kg"
        for v, orig in zip(flow["rows"], flow["initial"])
    )
    c["C_batches"] = [
        (b["records_seen"], b["records_inserted"], b["records_skipped"]) for b in flow["batches"]
    ] == [(3, 3, 0), (1, 0, 1), (85, 85, 0), (1, 1, 0)]
    c["C_flow"] = flow["completed"] and flow["passed"]
    c["no_page_error"] = not any(modes[k] or flow[k] for k in ("errors", "blocked"))
    print(
        json.dumps(
            dict(checks=c, contrast=ratios, passed=sum(c.values()), total=len(c)),
            ensure_ascii=False,
            indent=2,
        )
    )
    return all(c.values())


if __name__ == "__main__":
    sys.exit(0 if verify(Path(sys.argv[1])) else 1)
