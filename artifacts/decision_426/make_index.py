"""Build the static comparison and paired report catalogue from the evidence tree."""

import csv
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def link(path, caption):
    assert (ROOT / path).is_file(), path
    return f'<a href="{escape(str(path))}" target="_blank" rel="noopener">{caption}</a>'


def report(case):
    return [f"periods/web-{version}/{case}/month-390/first.png" for version in ["old", "final"]] + [
        f"periods/{stage}/{case}/month.md" for stage in ["before", "after"]
    ]


def training(case, image, receipt=None):
    folder = f"{case}-390"
    return [f"training/{stage}/{folder}/{image}.png" for stage in ["before", "after"]] + [
        f"training/{stage}/{receipt or folder + '/proof.json'}" for stage in ["before", "after"]
    ]


def apple(before, after):
    return [
        f"apple/before390/{before}.png",
        f"apple/after390/{after}.png",
        "apple/before390/steps.json",
        "apple/after390/steps.json",
    ]


PAIRS = {
    "R01": training("skip", "reading", "transactions.json"),
    "R02": [
        "offline/before/synced/reconnect.png",
        "offline/after/synced/review.png",
        "offline/before/synced/receipt.json",
        "offline/after/synced/receipt.json",
    ],
    "R03": training("left", "reading", "side_receipts.json"),
    "R04": apple("activity", "activity"),
    "R05": report("both_up"),
    "R06": training("cross", "progress"),
    "R07": training("stopped", "progress"),
    "R08": report("peak"),
    "R09": apple("import", "weight"),
    "R10": apple("activity", "energy"),
    "R11": report("incline_prior"),
}
EXTRA = {
    "R01": [("training/after/skip-390/manual.png", "手动记录")],
    "R02": [
        ("offline/after/synced/readonly.png", "确认后只读"),
        ("offline/after/discard/receipt.json", "放弃回执"),
        ("offline/after/legacy/legacy-detail.png", "旧稿恢复"),
    ],
    "R03": [("training/after/right-390/reading.png", "右侧对照")],
    "R04": [("apple/after390/distance.png", "距离核对"), ("apple/upgrade.json", "升级回执")],
    "R05": [("periods/after/opposite/month.md", "反向对照")],
    "R06": [
        ("replay/after/period/order_cross/week.md", "同场周报"),
        ("replay/after/period/tie_extra/month.md", "同刻月报"),
    ],
    "R07": [
        ("training/after/stopped-390/original.png", "中止原组"),
        ("replay/after/period/pri_stop/month.md", "月报"),
    ],
    "R08": [
        (report("valley")[0], "回升修前"),
        (report("valley")[1], "回升修后"),
        (report("valley")[3], "回升月报"),
        ("periods/web-final/peak/month-390/order.png", "六组原件"),
    ],
    "R09": [("apple/after390/chosen.png", "选择后")],
    "R10": [("apple/after390/confirmed.png", "核对后")],
    "R11": [
        ("periods/web-final/incline_prior/month-390/point5.png", "末组证据"),
        ("periods/after/incline_prior/week.md", "已签周报"),
        ("periods/after/two_prior/month.md", "同等变化"),
    ],
}


def compare(row):
    num = row["编号"]
    before, after, old, new = PAIRS[num]
    columns = []
    for ver, image, record in [("4.25", before, old), ("4.26", after, new)]:
        title = f"{ver} 实测"
        text = escape(row[title])
        receipt = link(record, "报告全文" if record.endswith(".md") else "操作和读回")
        picture = link(image, f'<img src="{image}" alt="{ver} · {row["项目"]}截图">')
        columns.append(
            f"<article><header><b>{title}</b>{receipt}</header><p>{text}</p>{picture}</article>"
        )
    directory = row["证据目录"]
    links = [link(f"{directory}/README.md", "专项说明与脚本")]
    if directory == "apple":
        links.append(link("apple/replay.json", "独立单例"))
    links.extend(link(*pair) for pair in EXTRA[num])
    note = ""
    if directory == "apple":
        note = "<small>截图为综合导入，两场独立跑步中仅一场重导。单例统计见上方链接。</small>"
    return f"""<section id="{num}">
    <h2>{num}　{row["项目"]}</h2><p>{row["复现步骤"]}</p>
    <div class="pair">{"".join(columns)}</div>
    <p><b>定位</b>　{row["根因"]} <code>{row["代码位置"]}</code></p>
    <p><b>正常对照</b>　{row["正常对照"]}</p>
    <p><b>邻近场景</b>　{row["独立邻近场景"]}</p>
    <footer>{"".join(links)}<a href="#menu">返回目录</a></footer>{note}</section>"""


def catalogue():
    items = []
    for name, source in [("独立签发", "periods"), ("复现包", "replay")]:
        for doc in sorted((ROOT / source / "before").rglob("*.md")):
            relative = doc.relative_to(ROOT)
            sample = " / ".join(relative.parts[2:-1])
            old = link(relative, "4.25")
            new = link(str(relative).replace("/before/", "/after/"), "4.26")
            kind = "月报" if doc.stem == "month" else "周报"
            items.append(f"<li><span>{name} · {kind} · {sample}</span>{old}{new}</li>")
    assert len(items) == 145
    menu = link("periods/web-final/incline_prior/month-390-menu/download.md", "4.26")
    items.append(f"<li><span>菜单签发 · 月报 · incline_prior</span>{menu}</li>")
    return "".join(items)


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>HealthZIP 4.26 · 独立验收</title>
<style>
:root{color-scheme:light dark;--ink:#142f39;--muted:#465d6b;--accent:#07655b;--line:#d0e0e0;--card:#ffffffeb;--bg:#edf5f6;--label:#e0f4ee}
@media(prefers-color-scheme:dark){:root{--ink:#e8f4f5;--muted:#b6c7ce;--accent:#84ead6;--card:#172932;--line:#35515c;--bg:#0c1b22;--label:#174842}}
*{box-sizing:border-box;overflow-wrap:anywhere}
body{max-width:1220px;margin:auto;padding:clamp(12px,3vw,40px);color:var(--ink);background:var(--bg);
font:1rem/1.65 system-ui,"PingFang SC",sans-serif}
a{color:var(--accent);text-underline-offset:.2em}
a:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
h1,h2{text-wrap:balance;margin:.25em 0;font-size:clamp(1.4rem,3vw,2rem);line-height:1.4}
p{margin:.6em 0}small,code{color:var(--muted);font-size:.9rem}
main{display:grid;grid-template-columns:minmax(15rem,24%) minmax(0,1fr);gap:1.5rem;margin-top:1.6rem}
nav{align-self:start;position:sticky;top:1rem;display:grid;max-height:95vh;overflow:auto}
nav a{color:var(--ink);text-decoration:none;padding:10px;border-radius:12px;line-height:1.5}
nav a:hover,nav a[aria-current],input{background:var(--card)}
nav a[aria-current],b{color:var(--accent)}nav a[aria-current]{font-weight:700}
section,article{border:1px solid var(--line);border-radius:22px;padding:clamp(12px,2vw,22px);background:var(--card);min-width:0}
section{scroll-margin-top:1rem;margin-bottom:1.5rem}
.pair{display:grid;gap:1rem;grid-template-columns:1fr 1fr;margin:1.25rem 0}
article{border-radius:16px;display:grid;grid-template-rows:auto 1fr auto;padding:12px}
article+article{background:var(--label)}
header,footer,li{display:flex;align-items:center;gap:8px 18px;flex-wrap:wrap}
header{justify-content:space-between}footer a,li a{padding:9px 0}
img{display:block;width:100%;max-width:390px;margin:auto;border-radius:9px;border:1px solid var(--line)}
input{font:inherit;padding:10px;color:inherit;border:1px solid var(--muted);border-radius:10px;width:100%}
ul{padding:0}li{border-top:1px solid var(--line);padding:6px 0}li span{flex:1;min-width:8rem}
[hidden]{display:none}
@media(max-width:950px){main{grid-template-columns:100%}nav{position:static;max-height:none;grid-template-columns:1fr 1fr}nav a{padding:8px 5px}}
@media(max-width:620px){.pair{grid-template-columns:100%}nav{font-size:.92rem;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr))}nav a{min-height:44px}}
</style></head><body>
<small>HEALTHZIP　/　2026.12.16　/　隔离合成验收</small>
<h1>4.26 修前修后对照</h1>
<p>11 项修复　·　4,737 项 Python 测试通过　·　72 份签发重开原文一致</p>
<footer><a href="README.md">验收与边界</a><a href="issues.csv">逐项清单</a><a href="verification.json">回归回执</a>
<a href="#reports">291 份报告原文</a></footer>
<small>4.25　c4c7bd43　→　4.26　0320ae88　·　点击截图查看原图。Chromium 模拟视口，未测真机和真人。</small>
<main><nav id="menu" aria-label="修复项目">__NAV__<a href="#reports">报告原文</a></nav>
<div>__ROWS__
<section id="reports"><h2>报告原文</h2>
<p>145 对同输入周月报，另有 1 份从菜单签发的月报。原始 Markdown 保留各库内的组号和签发信息。</p>
<label for="q">按样本、来源或周期筛选</label>
<input id="q" type="search" placeholder="如 incline_prior、复现包、周报">
<small id="count" aria-live="polite"></small>
<ul>__DOCS__</ul><a href="#menu">返回目录</a></section></div></main>
<script>
const select=()=>{
  if(location.hash==="#menu" && document.querySelector("nav [aria-current]")){
    document.querySelector("nav").scrollIntoView();return;
  }
  const items=[...document.querySelectorAll("section")];
  const active=items.find(s=>s.id===location.hash.slice(1))||items[0];
  for(const item of items)item.hidden=item!==active;
  for(const a of document.querySelectorAll("nav a")){
    if(a.hash==="#"+active.id)a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
  if(location.hash)active.scrollIntoView();
};
addEventListener("hashchange",select);
select();
const search=document.querySelector("#q");
function filter(){
  const text=search.value.trim().toLowerCase();
  let shown=0;
  for(const item of document.querySelectorAll("li")){
    item.hidden=!item.querySelector("span").textContent.toLowerCase().includes(text);
    if(!item.hidden)shown+=item.querySelectorAll("a").length;
  }
  document.querySelector("#count").textContent="共 "+shown+" 份";
}
search.addEventListener("input", filter);
filter();
</script></body></html>
"""


def build():
    rows = list(csv.DictReader((ROOT / "issues.csv").read_text().splitlines()))
    assert [r["编号"] for r in rows] == list(PAIRS)
    labels = [
        "不适跳过",
        "离线结束",
        "单侧归属",
        "跑步去重",
        "月报方向",
        "场次交错",
        "中止追踪",
        "换序转折",
        "体重订正",
        "能量冲突",
        "月内重点",
    ]
    nav = "".join(
        f'<a href="#{r["编号"]}">{r["编号"]}　{name}</a>'
        for r, name in zip(rows, labels, strict=True)
    )
    return (
        PAGE.replace("__NAV__", nav)
        .replace("__ROWS__", "".join(map(compare, rows)))
        .replace("__DOCS__", catalogue())
    )


if __name__ == "__main__":
    (ROOT / "index.html").write_text(build(), encoding="utf-8")
