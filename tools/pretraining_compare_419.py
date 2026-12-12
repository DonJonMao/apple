"""Verify saved synthetic signatures, compare byte-identical inputs, and write a file:// reader."""
import argparse
import gzip
import hashlib
import json
from html import escape
from pathlib import Path

NAMES = {
    "ordinary": "不声明部位", "warmup": "历史热身插在工作组之前", "no_protocol": "无动作协议",
    "new_load": "未声明部位且今天换重", "diverge": "首组提高、后两组下滑", "reverse": "首组下滑、后两组提高",
    "rise": "三组全升", "fall": "三组全降", "level": "三组持平", "dip": "仅首组末次回落",
    "rise32": "同向提高，覆盖 3、3、2", "down32": "同向回落，覆盖 3、3、2",
    "different": "都提高但幅度不同", "opposing": "一升一降一平", "stable_fall": "持平与回落",
    "swapped": "仅计划第三项上斜回落", "same": "三项各自同序列", "bounce": "末次回升未回到前高",
    "partial": "一项记录不足", "sleep225": "主睡眠 225 分钟", "sleep480": "主睡眠 480 分钟",
    "sleep_missing": "缺主睡眠", "sleep_late": "睡眠记录晚到", "sleep_other": "睡眠来源改变",
    "sleep_unknown": "睡眠时间只有日期", "missing_state": "没填状态", "pain": "相关不适",
    "fatigue": "明显疲劳", "unknown": "不适未知", "one": "只有一次训练", "first": "首次训练",
    "only_first": "仅首组有新实绩", "recovered": "三组回升", "repeated": "重复偏低",
    "load": "当天计划换重", "both": "周报月报共用同一条实绩", "revised": "原组次数订正",
    "ineligible": "订正后原组失去资格", "late_report": "先开场后签周报", "backfill": "签发前训练事后补录",
}
STYLES = """
body {font:16px/1.6 system-ui,sans-serif;color:#173535;background:#eef4f4;margin:1em auto;max-width:1100px;padding:0 1em}
a {color:#086265;text-underline-offset:3px;display:inline-block;padding:.22em .35em}
h1,h2,h3,p {margin:.5em 0}
section {margin:2em 0}
article {background:white;border-radius:10px;padding:1em;min-width:0;overflow-wrap:anywhere}
.split {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:1em}
strong {color:#134b51}
small {color:#465c61}
img {display:block;max-width:100%;height:auto;margin:auto}
nav {margin:1em 0} nav a {margin:.25em;background:white;border-radius:5px}
details {padding:.25em 0} summary {cursor:pointer;color:#086265}
"""


def read(path):
    return json.loads(path.read_bytes())


def link(url, title):
    return f'<a href="{escape(url)}">{escape(title)}</a>'


def verify_receipt(directory, spec):
    path = directory / spec["file"]
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    assert hashlib.sha256(data).hexdigest() == spec["raw_sha256"], path
    return data.decode()


def service(root, side, case, item):
    folder = root / side
    meta = json.loads(verify_receipt(folder, item["ledger"]))["review"]
    assert all(meta[k] == item[k] for k in ("review_id", "cutoff_time", "schema_version", "today_reading"))
    verify_receipt(folder, item["input"])
    reading = meta["today_reading"]
    fields = ("headline", "action", "brief", "followup", "body", "reason", "reassess")
    assert verify_receipt(folder, item["visible"]) == "\n".join(reading[k] for k in fields if reading.get(k))
    out = [f'<p><strong>{escape(reading["headline"])}</strong></p>']
    out.extend(f"<p>{escape(reading[k])}</p>" for k in fields[1:5] if reading.get(k))
    if reading.get("reason"):
        out.append("<details><summary>为何先看这个动作</summary><p>" + escape(reading["reason"])
                   + "</p><p>" + escape(reading["reassess"]) + "</p></details>")
    for prop, title in (("input", "输入"), ("visible", "签发文字"), ("ledger", "训前回执")):
        out.append(link(side + "/" + item[prop]["file"], title))
    for entry in item["reports"]:
        label = {"week": "周报", "month": "月报"}[entry["period"]]
        data = json.loads(verify_receipt(folder, entry["receipt"]))
        assert all(data[k] == entry[k] for k in ("report_id", "created_at", "content_signature")), case
        verify_receipt(folder, entry["report"])
        out.extend([link(side + "/" + entry["report"]["file"], label),
                    link(side + "/" + entry["receipt"]["file"], label + "回执")])
    out.append(f'<p><small>服务签发 ID · {meta["review_id"]}</small></p>')
    return "".join(out)


def screen(root, side, case):
    prefix = f"browser-{side}/{case}/"
    folder = root / prefix
    report = read(folder / "receipt.json")
    assert not report["errors"]
    if side == "after":
        assert all(report["checks"].values()), case
    for kind, sha in report["raw_sha256"].items():
        raw = verify_receipt(folder, {"file": f"{kind}.json.gz", "raw_sha256": sha})
        data = json.loads(raw)
        if kind == "review":
            assert data["review"]["review_id"] == report["review_id"]
        else:
            assert data["report_id"] == report["reports"][kind]
    image = report["screen"]
    assert hashlib.sha256((folder / image["file"]).read_bytes()).hexdigest() == image["sha256"]
    same = report["focus"]["set"] == report["first"]["set"]
    out = ["<p><strong>记录落点与计划首组" + ("一致" if same else "不一致") + "</strong></p>"]
    titles = [("reading.txt", "页面原文"), ("why.txt", "理由"), ("inputs.json", "输入"),
              ("receipt.json", "落点回执"), ("history.png", "原组截图"), ("history.txt", "原组文字"),
              ("record.png", "定位截图"), ("review.json.gz", "页面签发"), ("week.md", "周报"),
              ("week.json.gz", "周报回执"), ("month.md", "月报"), ("month.json.gz", "月报回执")]
    out.extend(link(prefix + file, title) for file, title in titles if (folder / file).is_file())
    url = prefix + image["file"]
    out.append(f'<a href="{url}"><img src="{url}" alt="{case} 训前首屏" width="390" height="844" loading="lazy"></a>')
    return "".join(out)


def create(root):
    sides = ("before", "after")
    data = {s: read(root / s / "summary.json")["runs"] for s in sides}
    browser = {s: read(root / ("browser-" + s) / "summary.json")["failures"] for s in sides}
    assert data["before"].keys() == data["after"].keys()
    assert browser["before"].keys() == browser["after"].keys()
    assert not any(browser["after"].values())
    assert any("record-target" in failures for failures in browser["before"].values())
    cases = list(dict.fromkeys([*browser["before"], *data["before"]]))
    nav, blocks = [], []
    for case in cases:
        key, _, suffix = case.partition("-")
        title = NAMES[key] + {"plain": " · 未签周报", "unmarked": " · 首组未标参考", "": ""}[suffix]
        nav.append(link("#" + case, title))
        blocks.append(f'<section id="{case}"><h2>{title}</h2><small>{case}</small> {link("#top","返回目录")}')
        blocks.append('<div class="split">')
        for side in sides:
            blocks.append("<article><h3>" + ("修复前" if side == "before" else "修复后") + "</h3>")
            if case in data[side]:
                assert data["before"][case]["input"]["raw_sha256"] == data["after"][case]["input"]["raw_sha256"]
                blocks.append(service(root, side, case, data[side][case]))
            if case in browser[side]:
                original = (root / "browser-before" / case / "inputs.json").read_bytes()
                assert original == (root / "browser-after" / case / "inputs.json").read_bytes(), case
                blocks.append(screen(root, side, case))
            blocks.append("</article>")
        blocks.append("</div></section>")
    control = read(root / "controlled/receipt.json")["scenarios"]
    assert control["before418"]["refresh_calls"] == ["in-memory"] * 2
    assert control["attached"]["refresh_calls"] == ["in-memory"] and control["attached"]["same_signed_facts"]
    assert control["locked"]["locked"] and not control["locked"]["late_explanation_visible"]
    controls = [link("controlled/" + key + "/" + file, title) for key, file, title in (
        ("before418", "refreshed-390.png", "旧版刷新"), ("attached", "pending-390.png", "等待说明"),
        ("attached", "refreshed-390.png", "新版刷新"), ("locked", "result-390.png", "锁后迟到"))]
    controls.append(link("controlled/receipt.json", "受控回执"))
    text = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>HealthZIP 4.19 训前实测</title>
<style>{STYLES}</style><body id="top"><h1>从上次实绩到本场首组</h1>
<p>{len(data['before'])} 对服务签发，{len(browser['before'])} 对真实浏览器操作。使用隔离合成数据，无真实模型请求，未组织真人盲读。
同一组输入逐字节核对。服务与浏览器各自建库并签发，ID 和时间按各自回执查看。</p>
<p>前后两栏按签发字段展示，页面原文和截图保留实际显示顺序。点击原组截图、定位截图可分别查看观察对象和录入落点。</p>
{link('README.md','复现与阅读评审')} {link('before/summary.json','原签发索引')} {link('after/summary.json','新签发索引')}
<h2>刷新和锁定</h2><p>内存受控请求，旧版手动刷新后从 1 次变 2 次，新版仍为 1 次。首组完成后迟到的说明未展示。</p>
{''.join(controls)}<h2>选择案例</h2><nav>{''.join(nav)}</nav>{''.join(blocks)}</body></html>"""
    (root / "index.html").write_text(text, encoding="utf-8")
    print("Verified", len(data["after"]), "service pairs and", len(browser["after"]), "browser pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    create(parser.parse_args().evidence)
