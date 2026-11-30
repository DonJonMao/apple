"""Summarize final product-source browser measurements without rounding a gate."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

RUNS = {
    ("personal", "week"): "browser-personal-week-r2",
    ("100k", "week"): "browser-100k-week-r2",
    ("1m", "week"): "browser-1m-week-r1",
    ("personal", "month"): "browser-personal-month-r1",
    ("100k", "month"): "browser-100k-month-r1",
    ("1m", "month"): "browser-1m-month-r1",
}


def summarize(base):
    rows, errors = [], []
    for (scale, period), name in RUNS.items():
        folder = base / name
        required = [folder / filename for filename in ("summary.json", "generation.json", "reopen.json", "measured-source-manifest.json")]
        if not all(path.is_file() for path in required):
            errors.append({"run": name, "reason": "missing_measurement_artifacts"})
            continue
        summary, generation, reopened, manifest = [json.loads(path.read_text()) for path in required]
        changed = [name for name, digest in manifest.items() if hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest]
        valid = (summary.get("complete") is True and not changed
            and all(phase.get("complete") is True and len(phase.get("samples", [])) == 31
                and phase.get("download_frozen_markdown_exact") is True
                and phase.get("layout_pass") is True and phase.get("reading_captures_pass") is True
                for phase in (generation, reopened)))
        if not valid:
            errors.append({"run": name, "reason": "incomplete_or_failed_validation", "changed_product_files": changed})
        item = {"scale": scale, "period": period, "run": name, "correctness_complete": valid,
            "source_manifest_sha256": hashlib.sha256(required[3].read_bytes()).hexdigest(),
            "os_cache_cleared": summary.get("os_cache_cleared"), "concurrent_load": summary.get("concurrent_load"),
            "initial_host_load": summary.get("initial_host_load"), "phases": {}}
        for label, phase in (("generation", generation), ("reopen", reopened)):
            if not phase.get("complete"):
                continue
            item["phases"][label] = {"cold_sample_count": 1, "warm_sample_count": 30,
                "cold_interactive_ms": phase["samples"][0]["interactive_ms"],
                "warm_interactive_p95_ms": phase["warm"]["interactive_ms"]["p95"],
                "budgets": phase["budgets"], "layout_pass": phase["layout_pass"],
                "actual_frozen_chart_points_verified": all(sample["actual_plots"] for sample in phase["samples"]),
                "download_frozen_markdown_exact": phase["download_frozen_markdown_exact"]}
        rows.append(item)
    result = {"complete": len(rows) == len(RUNS) and not errors, "runs": rows, "errors": errors,
        "scope": "Original synthetic two-year/100001/1000001 health fixtures with unchanged time distribution and unknown training conditions; isolated product app; actual DOM identity/point/download checks; Chromium only; shared host and retained OS cache."}
    (base / "browser-final-summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    lines = ["# 新固定报告浏览器性能", "", "每档/每周期独立应用进程，冷样本各 1 次、热生成和重开各 30 次。OS 缓存未清空；与后台报告回归和全量测试有并行负载。正确性与速度分开；不以旧报告或预取代替新报告完成。", "", "| 原始合成夹具 | 周期 | 冷生成 s | 热生成 P95 s | 冷重开 s | 热重开 P95 s | 速度门禁 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        phases = row["phases"]
        if set(phases) != {"generation", "reopen"}:
            continue
        gen, reopen = phases["generation"], phases["reopen"]
        values = [gen["cold_interactive_ms"], gen["warm_interactive_p95_ms"], reopen["cold_interactive_ms"], reopen["warm_interactive_p95_ms"]]
        passed = all(phase["budgets"][key] for phase in phases.values() for key in ("cold_interactive_within_budget", "warm_30_p95_within_budget"))
        lines.append(f"| {row['scale']} | {row['period']} | " + " | ".join(f"{value / 1000:.3f}" for value in values) + f" | {'通过' if passed else '存在未达标'} |")
    lines += ["", "完整生成冷门禁 15 秒、热生成 P95 3 秒；重开冷 3 秒、热 P95 1 秒。门禁使用未四舍五入原值；表格仅显示三位小数。", "", f"当前完整性：{'六场景完整通过' if result['complete'] else '尚有缺失或未完成场景，不作为完整交付'}。完整源码清单、实际图点、冻结 ID、原始 31 次样本、下载字节及进程日志保留在各目录。", "", "阶段原始耗时和瓶颈见独立后端剖析；浏览器冷路径超标继续按失败保留。普通硬件、实体 iPhone、Safari、软键盘与人体有效性未验证。"]
    (base / "browser-final-summary.md").write_text("\n".join(lines) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, default=Path("artifacts/product_redesign_20261130/performance"))
    args = parser.parse_args()
    result = summarize(args.base)
    print(json.dumps({"complete": result["complete"], "runs": len(result["runs"]), "errors": result["errors"]}, ensure_ascii=False))
    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
