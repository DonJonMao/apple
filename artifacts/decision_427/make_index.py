"""Build the static, network-free reading guide from the signed outputs and screenshots."""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).parent
CASES = [
    (
        "baseline",
        "week",
        "① 周报",
        "11/23 – 11/29 · 变了哪两组",
        "一场训练，11 个成对组位。点第 4 组核实两次次数和睡眠，再切换同期中位数。",
    ),
    (
        "baseline",
        "month",
        "② 月报",
        "11 月 · 首组多做了，整场也增加了吗",
        "逐场核对平板四组。五次总数相同，首组、前三组与末组的分配发生了变化。",
    ),
    (
        "baseline",
        "pre",
        "③ 练前",
        "12/05 · 先做哪组，稍后留意哪组",
        "本次首组按 8–12 次记录。上次的余力属于历史实绩。稍后看第 4 组，并记录实际休息。",
    ),
    (
        "eight",
        "next",
        "④ 第 4 组 8 次",
        "12/05 · 快捷完成 11 / 8 / 7 / 8",
        "上次 6 次，本次 8 次。本次只有结束时刻。手记的 180 秒和上次约定的 180 秒性质不同。",
    ),
    (
        "five",
        "next",
        "第 4 组 5 次",
        "12/05 · 快捷完成 11 / 8 / 7 / 5",
        "本次记录偏低。开始时刻缺失，仍需确认这组开始前已完成了哪些工作组。",
    ),
    (
        "early",
        "next",
        "仅完成首组",
        "12/05 · 快捷完成 11 次后结束",
        "首组已记录。第 4 组尚无新结果，其余动作也未记录。点开标题可分别核实首组和上次末组。",
    ),
    (
        "plateau_easier",
        "month",
        "余力上升",
        "同样 10 次 · 最近两次余力均为 3",
        "完整六场自报序列为 0、1、1、2、3、3。最近两场一样，整段仍有变化。",
    ),
    (
        "plateau_harder_stable",
        "month",
        "余力下降",
        "同样 10 次 · 最近两次余力均为 0",
        "相反序列为 3、2、2、1、0、0。零是有效自报，不能当成没有填写。",
    ),
    (
        "break",
        "week",
        "换重原组",
        "60 kg × 11 次和 65 kg × 8 次",
        "直接对照两版弹窗。两端都有记录，换重后不计算同重量差值。",
    ),
    ("step", "month", "加重后提高", "65 kg · 8、9、10 次", "同一新重量下次数提高，关注能否保持。"),
    (
        "step_plateau",
        "month",
        "加重后持平",
        "65 kg · 10、10、10 次",
        "核对相近次数时的余力和动作执行。",
    ),
    (
        "step_rebound",
        "month",
        "加重后回落",
        "65 kg · 12、11、10 次",
        "新段内连续回落，先查休息、动作执行和当天状态。",
    ),
    (
        "short",
        "pre",
        "短睡",
        "九组计划 · 今日睡眠 225 分钟",
        "对照此前同源三晚中位数 450 分钟。先核对记录完整性，结合当前感受和热身判断。",
    ),
    (
        "different",
        "pre",
        "改计划",
        "第 2 组改为 5–7 次",
        "上次 8 次仅作参考。首组按独立的 8–12 次计划，不为观察后组而跳组。",
    ),
    (
        "one_higher",
        "week",
        "切换参照",
        "最近少 2 次，同期高 1 次",
        "最近一场从 11 到 9。上周两场为 5 和 11，中位数 8。",
    ),
    (
        "m01",
        "month",
        "见顶转折",
        "两项卧推回落，夹胸持平",
        "11/16 见顶，11/25 回到月初记录。全月中位数和较短睡眠之后的反例仍可查。",
    ),
    (
        "incline_prior",
        "month",
        "117 组",
        "上斜第 2 组 · 15 到 8",
        "此前周报不能掩盖最近四次连续回落。",
    ),
    (
        "two_prior",
        "month",
        "并列重点",
        "两处同等重要的回落",
        "平板首组和上斜第 2 组都需要核实。点击行动可以查到两项。",
    ),
    (
        "back",
        "month",
        "留出甲",
        "背部训练 · 下拉与划船",
        "高位下拉第 2 组连续走低，末场两组合计 17 次。划船两组持平。",
    ),
    (
        "squat",
        "week",
        "留出乙",
        "跨年深蹲 · 三组合计 24 次",
        "两次训练跨年。首组增加 1 次，末组减少 1 次。无明确肌群归属，按动作看。",
    ),
]


def source(path):
    return (ROOT / path).read_text()


def link(path, label):
    assert (ROOT / path).is_file(), path
    return f'<a href="{path}" target="_blank" rel="noopener">{label} ↗</a>'


def card(key, kind, side):
    phase = "before" if side == "old" else "after"
    links = []
    if kind == "pre":
        base = f"pre/{phase}/{key}-390"
        doc = base + "/signed.txt"
        screen = json.loads(source(base + "/result.json"))["visible"]
        text = screen.split("查看签发原文")[0].strip()
        links.append(link(base + "/result.json", "操作与落点"))
    elif kind == "next":
        base = f"web/{side}/{key}/week-390-menu"
        doc = base + "/download.md"
        text = (
            source(doc)
            .split("## 本周判断", 1)[1]
            .split("## 任务表现", 1)[0]
            .split("历史高点")[0]
            .strip()[:1200]
        )
        links.append(link(f"follow/browser/{phase}/{key}/quick.json", "快捷录入原组"))
        links.append(link(f"pre/{phase}/{key}-390/first.png", "下次练前"))
    else:
        base = f"web/{side}/{key}/{kind}-390"
        doc = f"reports/{side}/{key}-{kind}.md"
        data = json.loads(source(f"reports/{side}/index.json"))[key + "-" + kind]
        text = "\n\n".join(
            data["brief"][field]
            for field in ("finding", "body", "action", "safety", "update")
            if data["brief"].get(field)
        )
        if key in ("baseline", "back", "squat"):
            links.append(link(f"reports/{side}/{key}-sets.json", "实绩原组"))
        else:
            links.append(link("web/receipts.json", "原组与点击"))
    image = base + ("/last.png" if key == "break" else "/first.png")
    assert (ROOT / image).is_file(), image
    for file, label in [
        ("action", "行动证据"),
        ("held", "展开持平"),
        ("aligned", "同期"),
        ("distribution", "逐场分布"),
        ("total4", "合计原组"),
        ("review-body", "今日状态"),
        ("review-later", "稍后关注"),
        ("land", "首组落点"),
    ]:
        p = f"{base}/{file}.png"
        if (ROOT / p).exists():
            links.append(link(p, label))
    caption = "修前 · 4.26" if side == "old" else "修后 · 4.27"
    label = "页面原文" if kind == "pre" else "签发摘录"
    return f'''<article><h3>{caption}</h3><div class="tools">{link(doc, "阅读原文全文")}{"".join(links)}</div>
    <a class="photo" href="{image}" target="_blank" rel="noopener"><img src="{image}" alt="{caption} · 产品实测"></a>
    <details open><summary>{label}</summary><p>{escape(text)}</p></details></article>'''


if __name__ == "__main__":
    menu = []
    items = []
    for i, (key, kind, label, title, explain) in enumerate(CASES):
        slug = key + "-" + kind
        menu.append(
            f'<button type="button" data-show="{slug}" aria-pressed="{str(i == 0).lower()}">{escape(label)}</button>'
        )
        cards = card(key, kind, "old") + card(key, kind, "new")
        items.append(
            f'<section id="{slug}" {"" if not i else "hidden"}><h2>{escape(title)}</h2><p>{escape(explain)}</p><div class="pair">{cards}</div></section>'
        )
    html = (
        (ROOT / "template.html")
        .read_text()
        .replace("<!--buttons-->", "".join(menu))
        .replace("<!--compare-->", "\n".join(items))
    )
    (ROOT / "index.html").write_text(html)
