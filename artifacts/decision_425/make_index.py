"""Generate a file:// comparison with no external assets, cookies or database access."""

import csv
import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
versions = ("4.24 · cda61244", "4.25 候选 · f5fbbbb8", "4.25 · 本次修正")
cases = [
    (
        "离线接续",
        "A 确认 45 kg × 11，B 只补备注或另记第 2 组 7 次。",
        "旧页把第 1 组覆盖成空。",
        "普通接续保住 11、7。混合锁、存储异常或迟到响应仍可使两页不一致。",
        "同一存储范围内单页编辑，接续后重读。独立连接与备份一致，11、7 各入账一次。",
        "单页正常，关闭原页重试、无锁禁写、原生前进后退缓存另验。",
        "offline",
        "second/05-received.png",
        "second/receipt.json",
        "README.md",
    ),
    (
        "热身中止",
        "上次 60 kg × 12。另场 24 kg 热身因痛中止，随后仅完成更轻或其他组位。",
        "仍可取得进阶候选。",
        "能识别中止，轻负荷或另一组却可解除限制。旧确认遇新冲突仍能写入。",
        "保留上次成绩及中止证据。旧确认拒写，计划保持 60 kg × 8–12，手记可用。",
        "另场原条件合格后可重评。仅完成其他行程不解除限制。",
        "training",
        "live/again.png",
        "cases.json",
        "acceptance.md",
    ),
    (
        "运动与能量",
        "重复导入同场 60 分钟跑步，分别给出 350 kJ 和 350 kcal，再加入新版本。",
        "同数异单位只显示首值。不同数值可能多记一场。",
        "可核对，但身体页仍可能从附属统计取回争议热量。",
        "只计一次。未选前不计争议能量，保留原单位和换算。拒绝的旧版本重导不撤销人工结果。",
        "零、缺项、等价换算、未知单位和不同来源独立运动。",
        "apple",
        "390/05-session.png",
        "matrix.json",
        "README.md",
    ),
    (
        "元数据重排",
        "78 kg、82 kg，订正晚间值为 80。人工选择后只换标签顺序。",
        "再次出现相同的体重候选。",
        "常规重排已通过，旧库独立选择和同步标识迁移仍有遗漏。",
        "最近实测 80，当日中位数 79。真实两次暂停保留两条，重导不翻倍。",
        "重复键的次数变化可区分。缺少批次依据的旧数据不自动删除。",
        "apple",
        "390/04b-weight-after.png",
        "390/browser.json",
        "README.md",
    ),
    (
        "并列末次",
        "同一时刻记两场，换成 60 kg × 5 和 65 kg × 13。另测并列后新增 7 次。",
        "默认高亮一场。",
        "同重已修，分成两种负荷后又选中一场。后继断点只带任一条。",
        "并列时不默认选中，打开两条。之后 7 次是唯一末次，断点显示两条并列和 7 次。",
        "同日早晚正反相差 8 次。本周实记 2 场，可比 0 场。",
        "periods",
        "tieload/month-390/first.png",
        "tieload/month-390/result.json",
        "README.md",
    ),
    (
        "条件与最近完成",
        "25 日、26 日均已确认，28 日缺条件。手选旧场次后返回最近完成。",
        "把旧段的提高当成当前行动依据。",
        "已修正早期缺项，反向时仍建议保持增加。动作进展遇并列会沿用旧对照。",
        "标明 28 日缺项，只呈现已确认段 8→10。导航同步原组和两个选择框，并列时手选。",
        "反向 26 日 10、28 日 11 仍可比。30 日中止单列。",
        "periods",
        "missing/month-390/first.png",
        "missing/month.json",
        "README.md",
    ),
    (
        "117 组月报",
        "把唯一连续下降移至上斜第 2 组，同动作第 1 组增加。",
        "列举方向，未指出连续四次回落。",
        "平板示例能突出，上斜样本丢失重点和近期小图。",
        "指出上斜第 2 组连续 4 次回落，15→8。保留反例、实测休息、执行与安全条件。",
        "平板第 1 组、单组、两组同时下降、换重和换器械。",
        "periods",
        "incline/month-390/first.png",
        "incline/month-390/result.json",
        "README.md",
    ),
    (
        "动作换序",
        "先后换序两次，原位置 9，新位置 10→7。",
        "首屏只说分段。",
        "能说清单次后移，两次换序时遗漏方向与日期。",
        "指出 11/25 从夹胸后移到前，点开三组实绩。只比较同位置，不把顺序当成原因。",
        "另测 12、9、8 后移，前移、重复同名、回升与两动作均持平。",
        "periods",
        "again/month-390/first.png",
        "again/month-390/result.json",
        "README.md",
    ),
    (
        "换侧与采纳",
        "单臂划船由左换右，尝试旧确认，再采纳右侧 22.5 kg × 8。",
        "回执缺侧别、器械和聚焦。",
        "常规换侧能阻止旧提交，批量回执仍缺工作组类型。",
        "按钮和回执均注明右侧、器械、动作及工作组。回执获焦，仅更新明确采纳的计划。",
        "实际值仍空，18 kg、6 次、余力 3 草稿保留。未知侧别不代猜。",
        "training",
        "side/accepted.png",
        "side/proof.json",
        "acceptance.md",
    ),
]


def link(path, text):
    assert (ROOT / path).is_file(), path
    return f'<a href="{escape(path)}" target="_blank" rel="noopener">{text}</a>'


def render():
    css = """
:root{color-scheme:light dark;--ink:#132f44;--hint:#40586b;--accent:#006c61;--paper:#f4f8fd;--card:#ffffffce;--line:#a6c6d3;--tint:#d2f3e9}
@media(prefers-color-scheme:dark){:root{--ink:#eef9fc;--hint:#c2d2df;--accent:#69e4cd;--paper:#091724;--card:#132839f2;--line:#455b6c;--tint:#103e43}}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at top left,var(--tint),transparent 44rem),var(--paper);color:var(--ink);font:1rem/1.65 system-ui,sans-serif}
main{width:min(1180px,94%);margin:auto;padding:2rem 0 4rem}small,p{color:var(--hint)}h1{font-size:clamp(1.8rem,4vw,3.3rem);line-height:1.16;letter-spacing:-.02em;margin:.6rem 0}h2,h3,figure{margin:.4rem 0}
a{color:var(--accent);text-underline-offset:.18rem;overflow-wrap:anywhere}a:focus-visible,button:focus-visible,summary:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
nav,footer,.more{display:flex;flex-wrap:wrap;gap:.45rem;margin:1.2rem 0}
button,nav a,.more a,footer a,summary{font:inherit;padding:.55rem .8rem;border-radius:1.15rem;border:1px solid var(--line);background:var(--card);color:var(--accent);cursor:pointer;text-decoration:none;min-height:44px}
button[aria-pressed=true]{color:var(--paper);background:var(--accent);border-color:var(--accent);font-weight:700}
section,details{padding:clamp(.8rem,2vw,1.4rem);border-radius:1.6rem;background:var(--card);border:1px solid var(--line);margin:1rem 0;box-shadow:0 12px 40px #173c5e08}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1.15rem}article{display:flex;flex-direction:column}article:last-child h3{color:var(--accent)}article p{margin-top:0}figure{margin-top:auto}img{width:100%;display:block;border-radius:1rem;border:1px solid var(--line)}figcaption{text-align:center;margin-top:.5rem}
.entry{padding:.75rem 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.entry a{margin-right:.72rem;display:inline-block}summary{font-weight:bold}strong{color:var(--accent)}
@media(max-width:730px){.grid{grid-template-columns:1fr}img{max-width:410px;margin:auto}nav{gap:.4rem}button{padding:.4rem .7rem}main{padding-top:1rem}}
"""
    page = [
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HealthZIP 4.25 · 三版实测</title><style>'
        + css
        + "</style><main>",
        "<strong>HealthZIP　/　4.25　　独立复核 · 2026-12-15</strong><h1>从实绩到原组，逐项核对</h1><p>同一类输入分别在三个版本中录入。选一项比较，点图查看原尺寸，点下方证据追到具体记录。全部使用合成数据和本地服务。</p>",
        "<footer>"
        + link("README.md", "验收与升级说明")
        + '<a href="issues.csv" download>逐项 CSV</a>'
        + '<a href="#originals">周月报原文</a></footer><nav aria-label="选择问题">',
    ]
    for i, row in enumerate(cases, 1):
        page.append(f'<button type="button" aria-controls="case{i}">{i:02}　{row[0]}</button>')
    page.append("</nav>")
    with (ROOT / "issues.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["编号", "主题", "操作", *versions, "正常对照", "方法", "证据"])
        for i, (title, step, old, can, new, control, area, picture, proof, doc) in enumerate(
            cases, 1
        ):
            page.append(
                f'<section id="case{i}"><h2>{i:02}　{title}</h2><p>{step}</p><div class="grid">'
            )
            folders = {
                "offline": ["before", "candidate", "after"],
                "training": ["base", "candidate", "after"],
            }.get(area, ["base", "candidate", "final"])
            for version, folder, what in zip(versions, folders, [old, can, new], strict=True):
                prefix = f"{area}/{folder}/"
                img = prefix + picture
                photo = link(img, f'<img loading="lazy" src="{img}" alt="{version} · {title}">')
                page.append(
                    f"<article><h3>{version}</h3><p>{what}</p><figure>"
                    + photo
                    + "<figcaption>"
                    + link(prefix + proof, "查看读回证据")
                    + "</figcaption></figure></article>"
                )
            page.append(
                "</div><p><strong>对照　</strong>"
                + control
                + '</p><div class="more">'
                + link(area + "/" + doc, "复现与结果")
            )
            for extra, label in {
                1: [
                    ("offline/after/inflight/receipt.json", "在途回执"),
                    ("offline/bfcache/receipt.json", "原生后退"),
                ],
                2: [
                    ("training/after/live/originals.png", "热身原组"),
                    ("training/recheck/results.json", "换回原条件"),
                ],
                3: [
                    ("apple/final/390/06-choices.png", "未选择"),
                    ("apple/final/390/08-confirmed.png", "已确认"),
                ],
                4: [("apple/final/older/migration.json", "旧库迁移")],
                5: [
                    ("periods/final/tie/week-390/aligned.png", "同期视图"),
                    ("periods/final/later/month-390/result.json", "后继断点"),
                ],
                6: [
                    ("periods/final/confirm/month-390/boundary0.png", "确认断点"),
                    ("training/after/single/back.png", "返回最近完成"),
                ],
                7: [
                    ("periods/final/dense/month-390/first.png", "平板第 1 组"),
                    ("periods/final/dense/month-320/first.png", "150% 字号"),
                    ("periods/final/dense/month-1440/first.png", "桌面深色"),
                ],
                8: [
                    ("periods/final/order/month-390/order.png", "三组实绩"),
                    ("periods/final/steady/month-390/first.png", "换序后持平"),
                ],
                9: [
                    ("training/after/side/right-button.png", "确认前"),
                    ("training/after/side/stale-receipt.png", "拒绝旧确认"),
                    ("training/after/side/retained.png", "原草稿"),
                ],
            }[i]:
                page.append(link(extra, label))
            page.append("</div></section>")
            w.writerow(
                [
                    f"{i:02}",
                    title,
                    step,
                    old,
                    can,
                    new,
                    control,
                    "合成库 · 正式服务 · Chromium",
                    area + "/" + folders[-1] + "/" + proof,
                ]
            )
    page.append('<details id="originals"><summary>按场景浏览周月报原文与签发字段</summary>')
    for path in sorted((ROOT / "periods/final").glob("*/*.md")):
        name = path.parent.name
        j = json.loads(path.with_suffix(".json").read_text())
        title = j["titles"].get("month") or j["titles"]["last"]
        page.append(
            '<div class="entry"><strong>'
            + name
            + " · "
            + ("月" if path.stem == "month" else "周")
            + "报</strong>　"
            + escape(title)
            + "<br>"
        )
        for folder, label in zip(["base", "candidate", "final"], versions, strict=True):
            page.append(link(f"periods/{folder}/{name}/{path.name}", label))
        page.append(
            link(f"periods/final/{name}/{path.stem}.json", "签发字段")
            + link(f"periods/final/{name}/raw.json", "原组")
            + "</div>"
        )
    page.append("""</details><p>限本机合成数据。未接入真实模型或生产环境，未验证真人训练效果。浏览器的页面写入保护限于共享同一存储范围的新版页面。</p></main>
<script>
const nav=[...document.querySelectorAll("nav button")], sections=[...document.querySelectorAll("main section")];
function select(i){nav.forEach((b,k)=>b.setAttribute("aria-pressed",k===i));sections.forEach((s,k)=>s.hidden=k!==i)}
nav.forEach((b,i)=>b.onclick=()=>{select(i);history.replaceState(null,"","#case"+(i+1))});
function locate(){const id=location.hash.slice(1);if(id==="originals")document.getElementById(id).open=true;
else select(Math.max(0,sections.findIndex(s=>s.id===id)))}
select(0);locate();window.addEventListener("hashchange",locate)
</script></html>""")
    (ROOT / "index.html").write_text("\n".join(page) + "\n")


if __name__ == "__main__":
    render()
