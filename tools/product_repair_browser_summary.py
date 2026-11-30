"""Summarize the six current-source Chromium runs with raw gate comparisons."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def download_complete(phase):
    download = phase.get("download") or {}
    samples = download.get("samples", [])
    report = (phase.get("samples") or [{}])[-1]
    return (download.get("cold_sample_count") == 1 and download.get("warm_sample_count") == 30
            and download.get("sample_count") == len(samples) == 31
            and download.get("warm", {}).get("n") == 30
            and isinstance(download.get("operation_interval_ms"), (int, float))
            and download["operation_interval_ms"] >= 0 and download.get("interval_outside_timing") is True
            and samples[0].get("label") == "cold"
            and all(sample.get("label") == f"warm-{index:02}" for index, sample in enumerate(samples[1:], 1))
            and all(sample.get("frozen_markdown_bytes_exact") is True
                    and sample.get("report_id") == report.get("report_id")
                    and sample.get("sha256") == report.get("markdown_sha256")
                    and sample.get("bytes") == download.get("bytes") for sample in samples))


def collect(base, run_names=None):
    pairs = [(scale, period) for scale in ("personal", "100k", "1m") for period in ("week", "month")]
    run_names = run_names or {f"{scale}:{period}": f"browser-{scale}-{period}" for scale, period in pairs}
    rows, errors = [], []
    for scale, period in pairs:
        name = run_names[f"{scale}:{period}"]
        folder = base / name
        paths = [folder / filename for filename in
                 ("summary.json", "generation.json", "reopen.json", "measured-source-manifest.json")]
        if not all(path.is_file() for path in paths):
            errors.append({"run": name, "reason": "missing_measurement_artifacts"})
            continue
        summary, generation, reopening, manifest = [json.loads(path.read_text()) for path in paths]
        root = Path(summary["source_root"])
        changed = [name for name, digest in manifest.items()
                   if not (root / name).is_file() or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest]
        valid = (summary.get("complete") is True and summary.get("product_source_stable") is True
                 and not summary.get("smoke_driver_trial_only") and not changed
                 and all(phase.get("complete") is True and len(phase.get("samples", [])) == 31
                         and phase.get("download_frozen_markdown_exact") is True
                         and download_complete(phase)
                         and phase.get("layout_pass") is True
                         and phase.get("reading_captures_pass") is True
                         and phase.get("native_point_selection", {}).get("selected_set_count", 0) > 0
                         and phase.get("existing_frozen_reports_unchanged") is True
                         for phase in (generation, reopening)))
        if not valid:
            errors.append({"run": name, "reason": "incomplete_or_failed_validation", "changed_product_files": changed})
        item = {"scale": scale, "period": period, "run": name, "correctness_complete": valid,
                "source_manifest_sha256": hashlib.sha256(paths[3].read_bytes()).hexdigest(),
                "os_cache_cleared": summary.get("os_cache_cleared"),
                "concurrent_load": summary.get("concurrent_load"),
                "initial_host_load": summary.get("initial_host_load"), "phases": {}}
        for label, phase in (("generation", generation), ("reopen", reopening)):
            if not phase.get("complete"):
                continue
            item["phases"][label] = {"cold_sample_count": 1, "warm_sample_count": 30,
                "cold_interactive_ms": phase["samples"][0]["interactive_ms"],
                "warm_interactive_p95_ms": phase["warm"]["interactive_ms"]["p95"],
                "budgets": phase["budgets"],
                "download": {key: value for key, value in (phase.get("download") or {}).items() if key != "samples"},
                "actual_frozen_chart_points_verified": all(sample.get("actual_plots") for sample in phase["samples"]),
                "native_point_selection": phase.get("native_point_selection"),
                "existing_frozen_reports_unchanged": phase.get("existing_frozen_reports_unchanged")}
        rows.append(item)
    return {"complete": len(rows) == 6 and not errors, "runs": rows, "errors": errors,
            "scope": "Original synthetic two-year/100001/1000001 fixtures; independent processes; one cold + 30 warm generation/open samples each; separate one cold + 30 warm actual downloads per generated/history page; actual DOM report identity, plotted values, native marker clicks, download bytes and frozen history preservation; Chromium, shared host, retained OS cache."}


def markdown(result):
    lines = ["# 定向修复后的实际浏览器性能", "",
        "每档每周期冷生成、冷重开各 1 次，热生成、热重开各 30 次。冷样本不能推导 P95；热路径使用 nearest-rank P95。OS 缓存保留，共享主机负载见各运行回执。浏览器生成/打开计时与服务端完整调用、下载、离线审计分别报告。", "",
        "| 原始合成夹具 | 周期 | 冷生成 s | 热生成 P95 s | 冷重开 s | 热重开 P95 s | 速度门禁 |",
        "| --- | --- | --- | --- | --- | --- | --- |"]
    for row in result["runs"]:
        if set(row["phases"]) != {"generation", "reopen"}:
            continue
        generation, reopening = (row["phases"][name] for name in ("generation", "reopen"))
        values = [generation["cold_interactive_ms"], generation["warm_interactive_p95_ms"],
                  reopening["cold_interactive_ms"], reopening["warm_interactive_p95_ms"]]
        passed = all(phase["budgets"][key] for phase in (generation, reopening)
                     for key in ("cold_interactive_within_budget", "warm_30_p95_within_budget"))
        lines.append(f"| {row['scale']} | {row['period']} | " + " | ".join(f"{value / 1000:.3f}" for value in values)
                     + f" | {'通过' if passed else '存在未达标'} |")
    lines += ["", "| 原始合成夹具 | 周期 | 下载页面 | 冷下载 n | 冷下载 s | 热下载 n | 热下载 P95 s | 操作间隔 ms |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in result["runs"]:
        for name, phase in row["phases"].items():
            download = phase.get("download") or {}
            cold, warm = download.get("cold_seconds"), download.get("warm", {})
            lines.append(f"| {row['scale']} | {row['period']} | {'生成页' if name == 'generation' else '历史页'} | "
                         + f"{download.get('cold_sample_count', 0)} | " + (f"{cold:.3f}" if cold is not None else "未测")
                         + f" | {warm.get('n', 0)} | " + (f"{warm['p95_seconds']:.3f}" if 'p95_seconds' in warm else "未测")
                         + f" | {download.get('operation_interval_ms', '未披露')} |")
    lines += ["", "完整冷生成 ≤15 秒、热生成 P95 ≤3 秒、冷重开 ≤3 秒、热重开 P95 ≤1 秒。门禁使用未四舍五入的原值。下载每个页面独立冷测 1 次、热测 30 次，实际点击至文件保存完成，每次逐字节及 SHA 核对同一份明确冻结报告；操作间隔与准备时间在点击计时外单独披露，不属于应用响应速度；取消样本不重试、不跳过。未设下载预算，不新增速度门禁。离线审计单次冷测独立报告，不推导审计 P95。", "",
              "正确性完整性：" + ("六场景均通过。" if result["complete"] else "尚有缺失或失败，不作为完整交付。"), "",
              "原始样本、受验源码清单、真实点选、历史版本选择、六宽度截图和冻结 Markdown 保留在各运行目录。实体手机、Safari、人体效度和部署未由此验证。"]
    if result["errors"]:
        lines += ["", "缺失或失败：", ""] + [f"- {error['run']}：{error['reason']}" for error in result["errors"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--run-map", type=Path, help="JSON map of personal:week etc. to run directory names")
    args = parser.parse_args()
    mapping = json.loads(args.run_map.read_text()) if args.run_map else None
    result = collect(args.base, mapping)
    (args.base / "browser-final-summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    (args.base / "browser-final-summary.md").write_text(markdown(result))
    print(json.dumps({"complete": result["complete"], "runs": len(result["runs"]), "errors": result["errors"]}, ensure_ascii=False))
    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
