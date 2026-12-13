"""Offline, standard-library checks over saved screenshots, chart projections and downloads."""

import json
from hashlib import sha256
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
runs = ["week-390", "month-390", "week-1440", "month-1440"]


def load(path):
    return json.loads(path.read_text())


def check(p, formal):
    data = load(p / "receipt.json")
    assert data["passed"] and data["synthetic"] and not data["errors"]
    assert data["controlled_calls"] == 1 and data["real_transport_attempts"] == 0
    assert data["judgment"] == load(p / "judgment.json")["status"] == "completed"
    assert data["pending"]["id"] != data["completed"]["id"]
    assert data["completed"]["preceding"] == data["pending"]["id"]
    assert data["read_ledger"]["joint_period_report"] == 2
    for stage in ("pending", "completed", "history", "facts-again"):
        this = data[stage]
        assert this["keyboard_return"]
        assert load(p / f"{stage}.json") == load(p / "pending.json")
        assert this["title"] in (p / f"{stage}.txt").read_text()
        for key in ("title", "snapshot", "refs", "version"):
            assert this[key] == data["pending"][key]
        assert sha256((p / f"{stage}.md").read_bytes()).hexdigest() == this["sha256"]
        assert (p / f"{stage}-proof.png").is_file()
    for live, saved in [("pending", "facts-again"), ("completed", "history")]:
        assert data[live] == data[saved]
        assert (p / f"{live}.md").read_bytes() == (p / f"{saved}.md").read_bytes()
    total = {
        "path": str(p.relative_to(HERE)),
        "title": data["pending"]["title"],
        "pending_id": data["pending"]["id"],
        "completed_id": data["completed"]["id"],
        "preview_s": data["button_to_preview_s"],
        "completion_including_pause_s": data["button_to_explanation_s"],
        "controlled": 1,
        "transport": 0,
        "warning": "资料或用途审核已有更新" in (p / "completed.txt").read_text(),
    }
    if formal:
        assert data["unchanged_authority"] and not total["warning"]
        geom = load(p / "geometry.json")
        assert len(geom["status"]) == 1 and geom["gap"] >= 0
        assert geom["heading"] == total["title"]
        text = (p / "expanded.txt").read_text()
        assert "最重要的例外 · 上斜哑铃卧推" in text
        if data["period"] == "week":
            title = "胸大肌 · 仅看杠铃平板卧推，倾向进步（有一定把握）"
            scope = "本段只核对所选任务在本周内的身体配对，跨周相邻场次另看。已有练前记录，本周内尚无可用的跨场配对。"
            assert "11/16　6:45" in text and "11/23　7:30" in text
            assert "下周这项解释可复核 · 杠铃平板卧推" in text and "下周优先关注" not in text
            for artifact in ["expanded.txt", "completed.md", "history.md"]:
                body = (p / artifact).read_text()
                assert title in body and scope in body
            earlier = (HERE / "probe" / "pre-scope" / p.name / "expanded.txt").read_text()
            assert "下周优先关注 · 杠铃平板卧推" in earlier and "但尚无可用的跨场配对" in earlier
            total["explanation_title"] = title
            total["body_scope"] = scope
        total["gap"] = geom["gap"]
        total["next"] = text.split("下一步\n", 1)[1].splitlines()[0]
    return total


def report(row):
    prefix = row["path"]

    def a(path, text):
        assert (HERE / prefix / path).exists()
        return f'<a href="{prefix}/{path}">{text}</a>'

    def shot(name, caption):
        figure = a(name + ".png", f'<img loading="lazy" alt="{caption}" src="{prefix}/{name}.png">')
        links = " · ".join(
            a(name + ext, desc)
            for ext, desc in [
                ("-proof.png", "原组与修订"),
                (".txt", "页面文字"),
                (".json", "图表"),
                (".md", "下载件"),
            ]
        )
        return f"<figure><figcaption>{caption}</figcaption>{figure}{links}</figure>"

    title = ("周报" if prefix.startswith("week") else "月报") + (
        " · 390 × 844" if prefix.endswith("390") else " · 1440 × 900"
    )
    links = [
        ("expanded.png", "综合解释截图"),
        ("expanded.txt", "综合解释全文"),
        ("history.png", "重开解释版"),
        ("history.md", "重开下载"),
        ("facts-again.png", "重开事实版"),
        ("facts-again.md", "重开下载"),
        ("geometry.json", "提示位置"),
        ("judgment.json", "签发研判"),
        ("reply.json", "受控响应"),
        ("facts.json.gz", "事实签发件"),
        ("explanation.json.gz", "解释签发件"),
        ("receipt.json", "回执"),
    ]
    if prefix.startswith("week"):
        links.insert(2, ("aligned.png", "切换同期"))
    return f"""<section id="{prefix}"><h2>{title}</h2><p>「{escape(row["title"])}」</p><p>「{escape(row["next"])}」</p>
    <div class="pair">{shot("pending", "正在生成解释")}{shot("completed", "已保存综合解释")}</div>
    <p>{" · ".join(a(*v) for v in links)}</p>
    <small>实测提示与日期间距 {row["gap"]:.1f} px。点击后 {row["preview_s"]:.2f} 秒见事实版。{row["completion_including_pause_s"]:.2f} 秒见解释版，含受控等待及操作。</small></section>"""


def main():
    formal = [check(HERE / n, True) for n in runs]
    probes = [check(p.parent, False) for p in sorted((HERE / "probe").rglob("receipt.json"))]
    assert len(probes) == 8 and sum(r["warning"] for r in probes) == 4
    rejected = HERE / "rejected" / "week-390"
    failure = load(rejected / "judgment.json")
    assert failure["status"] == "unavailable" and failure["reason_code"] == "model_response_invalid"
    assert (
        load(rejected / "receipt.json")["controlled_calls"] == failure["audit"]["model_calls"] == 2
    )
    assert load(rejected / "pending.json") == load(rejected / "completed.json")
    assert all(not attempt["publication_valid"] for attempt in failure["audit"]["attempts"])
    data = dict(
        formal=formal,
        probes=probes,
        rejected={"path": "rejected/week-390", "controlled": 2, "reason": failure["reason_code"]},
        controlled=sum(r["controlled"] for r in formal + probes) + 2,
        transport=0,
    )
    (HERE / "summary.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>解释等待与重开 · HealthZIP</title>
    <style>body{margin:auto;padding:16px;max-width:1060px;font:16px/1.7 system-ui,sans-serif;color:#193536;background:#f4f8f6;overflow-wrap:anywhere}h1{font-size:1.75rem}h2{font-size:1.28rem}a{color:#006367;text-underline-offset:3px}section{background:#fff;padding:clamp(12px,3vw,24px);margin:1.2em 0;border-radius:16px}figure{margin:0;min-width:0}figcaption{font-weight:bold}img{max-width:100%;display:block;margin:.6em auto;box-shadow:0 1px 5px #153c3820}.pair{display:grid;gap:16px}@media(min-width:700px){.pair{grid-template-columns:1fr 1fr}}small{color:#445e59}</style>
    <nav><a href="../index.html">返回总览</a> · <a href="README.md">说明</a> · <a href="success.py">浏览器脚本</a> · <a href="audit.py">复核脚本</a> · <a href="summary.json">汇总</a></nav>
    <h1>等解释时，事实版已经可以读</h1><p>周报和月报各走通手机与桌面两种视口。4 次正式验证均在等待时打开原组、按 Esc 返回、下载，放行受控响应后再分别重开两份签发。首屏图表、标题、原组修订一致，两份下载各自重开字节不变。另有 8 次成功排查和 1 次拒绝（含一次重试），合计进程内模拟响应 14 次，真实模型 0 次。</p>
    <p>周报下一步先看上斜，综合解释写「胸大肌 · 仅看杠铃平板卧推，倾向进步（有一定把握）」，上斜列为例外。首屏对照 11 月 16 日和 23 日两晚，解释层写「本段只核对所选任务在本周内的身体配对，跨周相邻场次另看。」<a href="probe/pre-scope/week-390/expanded.txt">修正前</a> · <a href="week-390/expanded.txt">修正后</a> · <a href="rejected/week-390/judgment.json">中间版本拒绝记录</a></p>
    <p>修正等待提示重复及与日期重叠。<a href="probe/initialized/week-390/pending.png">修正前</a> · <a href="week-390/pending.png">修正后</a>。另有初建知识库的<a href="probe/week-390/completed.png">审核更新提示</a>，预先准备索引后未出现。</p>
    <nav><a href="#week-390">手机周报</a> · <a href="#month-390">手机月报</a> · <a href="#week-1440">桌面周报</a> · <a href="#month-1440">桌面月报</a></nav>"""
    (HERE / "index.html").write_text(page + "".join(map(report, formal)) + "</html>\n")
    print(
        "4 final + 8 probes + 1 rejected, 14 in-memory responses, 0 real transports, 8 final downloads matched."
    )


if __name__ == "__main__":
    main()
