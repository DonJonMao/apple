"""Check browser receipts against signed data, then render an entirely offline index."""

import gzip
import hashlib
import json
from html import escape
from pathlib import Path

BASE = Path(__file__).resolve().parent
CASES = {
    "main": (
        "先签周报，再看完整走势",
        "三组约定休息 180 秒，实际休息都没填。11 月 25 日两项卧推都少 2 次，夹胸持平。月内高点没保持住，不能单凭月中成绩增加训练量。",
    ),
    "midweek": (
        "周报后又练了一次",
        "11 月 22 日周报后，只多了 25 日一场。月报应完整保留先升后降、夹胸持平和睡眠反例。下阶段先看同条件能否回升并保持。",
    ),
    "none": (
        "同样的月份，没有先签周报",
        "动作、组位、日期和可见数据都相同。月报正文中的月内走势、身体解释和下次安排应和前两例相同。",
    ),
    "wednesday": (
        "周三提前查看",
        "上周同期只有 16 日 1 场，12 对 8 差 4 次。到周日，上周同期有 2 场，中位数 11 对 8 差 3 次。两次查看相对于上次实绩都少 2 次。",
    ),
    "partial": (
        "只练了换重后的平板",
        "12 月 5 日只保存平板合计外重 65 kg × 9 次。上斜最后一组仍是 11 月 25 日的每只 20 kg × 8 次，不能说已经回升。",
    ),
    "rise": (
        "平板换重，上斜回升",
        "另一位合成训练者保存平板 65 kg × 11 次和上斜每只 20 kg × 10 次。只能减弱上斜的持续回落判断，下一次看能否保持。",
    ),
    "rest_changed": (
        "只有这一次手填了实际休息",
        "上斜实际休息这次手填 185 秒，以前没填。8→10 次仍可读，不能视作原条件下已经回升。未从时刻间隔或约定休息补写。",
    ),
    "level": (
        "平板这次仍是 8 次",
        "8→8 次不再下降，但仍低于此前的 10 次。再有同条件回升才会削弱持续偏低的判断。",
    ),
    "corrected": (
        "旧基准后来订正为受限",
        "原平板的动作质量和不适标记已订正。新组保留 8 次，旧组失去比较资格。旧周报重开仍是签发时的原文。",
    ),
    "late": (
        "上周训练，本周补录",
        "11 月 28 日实际完成的平板在 12 月 5 日补记。保持本周无实绩，不算作签发后的新表现。",
    ),
    "before_anchor": (
        "补录发生在原基准之前的训练",
        "11 月 23 日的补录早于 25 日的基准。原基准保留。点开平板可核对原组和补录。",
    ),
    "before_signature": (
        "资料截止之后、实际签发之前",
        "前期资料截至 11 月 29 日，12 月 2 日签发。12 月 1 日的组于 5 日补记。它计入本周训练，不能当作签发后的复核结果。",
    ),
    "back": ("背部留出", "高位下拉 10→8→6 次，划船 7→8→9 次。动作方向不同，下次先核对高位下拉。"),
    "back_reversed": (
        "只反转背部训练的时间顺序",
        "相同的次数集合倒序后，原来回落的高位下拉转为提高。现在应该优先核对划船。",
    ),
    "back_extra": (
        "另有一次平板记录",
        "新增 11 月 18 日的平板单场记录。月报单列胸部覆盖，背部判断和主行动不变。",
    ),
}


def frozen(path):
    with gzip.open(path) as handle:
        return json.load(handle)


def link(path, label):
    assert path.is_file(), path
    return f'<a href="{escape(str(path.relative_to(BASE)))}">{escape(label)}</a>'


def reading(stage, case):
    ui = BASE / (stage + "-ui") / case
    records = BASE / stage / case
    receipt = json.loads((ui / "receipt.json").read_text())
    signed = frozen(ui / "summary.json.gz")
    docs = sorted(records.glob("*.md"))
    assert signed["brief"] == frozen(docs[-1].with_suffix(".summary.json.gz"))["brief"]
    assert (
        hashlib.sha256((ui / "download.md").read_bytes()).hexdigest()
        == receipt["download"]["sha256"]
    )
    assert (
        receipt["download"]["frozen_exact"] and receipt["model_calls"] == 0 and receipt["unchanged"]
    )
    assert all(v["overflow"] <= 1 for k, v in receipt.items() if k.startswith("first-"))
    assert all(
        not line or line in (ui / "download.md").read_text() for line in signed["brief"].values()
    )
    name = "修前 · 4.20" if stage == "before" else "修后 · 4.21"
    links = [
        link(ui / "first-390-100.png", "手机"),
        link(ui / "download.md", "实际下载"),
        link(ui / "receipt.json", "浏览器核对"),
        link(ui / "input.json.gz", "合成输入"),
        link(ui / "summary.json.gz", "冻结摘要"),
    ]
    links.extend(
        link(ui / (k + ".png"), k.removeprefix("first-").replace("-", " / ") + "%")
        for k in receipt
        if k.startswith("first-") and k != "first-390-100"
    )
    links.extend(link(doc, "签发 " + doc.stem) for doc in docs)
    parts = [f'<div class="{stage}"><h3>{name}</h3>']
    if case == "main":
        weekly = frozen(docs[0].with_suffix(".summary.json.gz"))["brief"]
        parts += [
            "<small>11.29 · 周报</small>",
            f"<p>{escape(weekly['finding'])}</p><p>{escape(weekly['action'])}</p><small>11.30 · 月报</small>",
        ]
    parts += [
        f"<p>{escape(signed['brief'][role])}</p>"
        for role in ("finding", "body", "action", "safety", "update")
    ]
    parts.append("<nav>" + "".join(links) + "</nav></div>")
    return "".join(parts), receipt, signed


def build():
    output = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>HealthZIP · 周月报对照</title>
<style>
*{box-sizing:border-box}body{max-width:1100px;margin:auto;background:#f4f6f5;color:#173134;padding:clamp(14px,3vw,32px);font:17px/1.65 system-ui,sans-serif;overflow-wrap:anywhere}
h1,h2,h3,p{margin:0 0 .6em}h1{font-size:1.7em}h2{font-size:1.28em}h3{font-size:1em;color:#536768}
header{padding:1.5rem 0}article{background:#fff;padding:clamp(.8em,2vw,1.6em);margin:1em 0;border-radius:12px}
nav{display:flex;gap:.4em .8em;flex-wrap:wrap;font-size:.93em}a{color:#005e59;text-underline-offset:.25em}
.row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1em}.before,.after{padding:1em;background:#f6f7f8;border-radius:8px}.after{background:#e7f6ef}
small{font-weight:600;color:#236454}article footer{margin-top:1em}code{font-size:.9em}
@media(max-width:690px){.row{grid-template-columns:1fr}.after{order:-1}body{font-size:16px}}
</style><header id="top"><small>HealthZIP · 4.21 / 合成数据</small><h1>一次签发之后，什么真的变了？</h1>
<p>15 组独立对照，每版 28 份服务签发。浏览器另用同一组业务输入，在隔离数据库重新签发，逐例核对手机文字、下载字节和查看前后的记录。点击证据取自修后工作台。</p>"""
    ]
    output += [
        "<nav>"
        + "".join(
            f'<a href="#{key}">{i:02} {name}</a>'
            for i, (key, (name, _)) in enumerate(CASES.items(), 1)
        )
        + "</nav></header>"
    ]
    for i, (case, (title, note)) in enumerate(CASES.items(), 1):
        before, _, _ = reading("before", case)
        after, receipt, signed = reading("after", case)
        click = receipt["drill"]
        ui = BASE / "after-ui" / case
        (point,) = [p for p in signed["records"] if p["id"] == click["selected"]]
        assert (
            point["revision"] == click["revision"]
            and point["value"] == click["reps"]
            and point["set_position"] == 1
        )
        assert click["selected"] in (ui / "original.txt").read_text()
        title = f"{i:02}　{title}"
        output += [
            f'<article id="{case}"><h2>{escape(title)}</h2><p>{escape(note)}</p><div class="row">{before}{after}</div><footer>'
        ]
        label = f"{point['date']} · {point['exercise']}第 {point['set_position']} 组 · {point['value']:g} 次 · 修订 {point['revision']}"
        output += [
            f"<p>核对入口　{escape(click['link'])}<br>定位到 {link(ui / 'original.png', label)}。查看后实绩与原签发保持不变。</p>"
        ]
        if case == "midweek":
            output += [
                f"<p>查看身体配对　{link(ui / 'body.png', '11 月 21 日至 25 日')}　{link(ui / 'counterexample.png', '11 月 10 日睡眠 405 分钟的反例')}</p>"
            ]
        output += ['<a href="#top">回到目录</a></footer></article>']
    output += [
        '<footer><a href="README.md">复现与验证说明</a>　<a href="targeted.log">定向测试</a>　<a href="late-recheck.log">迟到与历史对照</a></footer></html>'
    ]
    (BASE / "index.html").write_text("\n".join(output))


if __name__ == "__main__":
    build()
