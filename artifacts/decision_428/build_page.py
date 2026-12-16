"""Build the local comparison viewer directly from the retained signed texts."""

from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Editorial annotations live outside the two verbatim product panes.
CASES = [
    ("eight", "第 4 组 · 6 → 8", "11/26 与 12/05，平板 60 kg。前三组均 11、8、7。",
     "次数多 2 次。新一端有手记 180 秒，前一端只有推算间隔。缺开始时刻，持续下降问题仍未解除。",
     "打开上次关注与原组核对 6、8，再打开最初两组查 7、6。", "eight/week-390-menu/first"),
    ("five", "第 4 组 · 6 → 5", "只改变 12/05 末组，其他工作组和条件与 8 次分支相同。",
     "少 1 次，观察偏低是否重现。相同的条件缺口仍限制同条件下降判断。",
     "按同一动作和第 4 组核对两端，切换同期看两周各自分母。", "five/week-390-menu/first"),
    ("early", "只完成首组", "12/05 只完成平板首组 11 次。其余组无新实绩。",
     "末组等待原本正确。这次增加原问题的前值、日期和改变判断的条件。不能用首组代答，不能算零。",
     "点上次关注只看 11/26 末组，点标题另查 12/05 首组。", "early/week-390-menu/first"),
    ("early-month", "月报里的待办", "12/06 周报签发后 10 分钟签发 12 月月报，仍只有首组。",
     "等待提示点名缺的组位。一次首组记录不能成为月内走势。", "在原组里核对等待项及最近依据。", ""),
    ("pre", "只做平板后再练前", "12/08 打开回顾，12/05 只做平板，另两项停在 11/26。",
     "首组入口与末组观察分开。计划、上次实绩及今日输入分开，不能把上斜和夹胸写成 12/05 新增。",
     "看原第 4 组后点记录按钮，主入口仍到计划第 1 组。", ""),
    ("second", "下一周只做上斜", "12/08 手选上斜，每只 20 kg，记录 10、8、7、7。",
     "突出唯一有差值的第 4 组。平板保留 12/05 实绩，不当成本周新增。",
     "看 12/13 签发的周报，查上斜的 11/26 和 12/08 两组。", ""),
    ("corrected", "历史订正 · 8 → 9", "12/13 从日历打开 12/05 末组，更正次数并保存。",
     "订正和训练分别记账。11/26 至订正后为增加 3 次，未多算一场，条件缺口仍在。",
     "查同一 UUID 的两次修订，再开最初下载比对哈希。", ""),
    ("reissue", "月报重新签发", "保留 12/08 上斜，12/05 平板只改末组。",
     "合并同场组位。两项各只有一场，不能互相比较，也不能用订正代替新训练。",
     "对照订正前的本月报告，按组位查看签发身份。", ""),
    ("A", "每场都做 32 次", "平板五场总数相同，另有上斜、夹胸。",
     "原有分布能力保留，新增具体日期与中间组。总数相同不能说明各组表现一致。",
     "从分布查首末场向量，再按组位查每场原值。", "baseline/month-390/first"),
    ("B", "加一个首次动作", "在 A 上仅增加 11/26 的新动作卧推 1 组 9 次。",
     "原来丢失的平板分布现在仍可见。新增动作缺历史，不给它趋势。",
     "分别对照 A、B 平板的 20 个原组，再查新增一组。", "B/month-390/first"),
    ("complex", "六动作与反方向", "原三项加入新动作、辅助推举缺组及窄握卧推反向变化。",
     "平板和窄握的薄弱组位不同。合计与缺失须分开，不能用一个方向代表整个部位。",
     "查看两项首末场向量及窄握首组连续五点。", "complex/month-390/first"),
    ("middle", "只在中间组回落", "11/04、11/11、11/18 第 2 组 9、8、7 次，首末均 8 次。",
     "旧版方向已正确，现在补全日期。首末都持平不等于整场没有变化。",
     "标题进入第 2 组完整轨迹。", "middle/month-390/first"),
    ("offset", "中间两组互抵", "平板第 2 组 8 到 10，第 3 组 8 到 6，合计每场 32。",
     "把两组相反变化放在一起看。不能拿合计抵消单组事实。", "查连续回落及首末场四组。", ""),
    ("ease", "自报余力增加", "每场 10 次，自报 RIR 从 0 到 3。",
     "只能提示同样任务可能更轻松。不能据此确认最大力量或自动加重。", "逐场查次数、RIR 和限定词。", ""),
    ("hard", "自报余力减少", "每场 10 次，自报 RIR 从 3 到 0。",
     "精确 0 是记录值。更吃力是可能解释，不能确定整体恢复不足。", "与上一例对照相同次数的自报原值。", ""),
    ("peak", "月中提高后回落", "第 2 组依次为 8、11、9、7。",
     "指出月中高点及其后两次回落。不能用最近两个数概括整月。", "查 11/11 高点及两次后续实绩。", ""),
    ("m01-month", "睡眠反例", "两次回落前各睡 450 分钟，睡 405 分钟那次从 9 增至 10。",
     "原有反例仍保留。优先展示回落两端、再找反例，不能推断整体恢复。",
     "点击看配对，核对 11/21、11/25 和反例 11/10 的来源与可见时刻。", "m01/month-390/body"),
]
EXTRA = {
    "eight": [("本次两端", "chain/new/action.png"), ("最初两组", "web/origin.png"),
              ("上周同期", "web/new/eight/week-390-menu/aligned.png"), ("后续月报", "chain/new/eight-month.md")],
    "five": [("两端原组", "web/new/five/week-390-menu/action.png"), ("后续月报", "chain/new/five-month.md"),
             ("再练前", "pre/after/five-390/visible.txt")],
    "early": [("待核对原组", "web/new/early/week-390-menu/action.png"), ("再练前", "pre/after/early-390/visible.txt")],
    "pre": [("展开末组", "pre/after/eight-390/review-later.png"), ("主按钮落点", "pre/after/eight-390/land.png")],
    "second": [("第二周首屏", "chain/new/second.png"), ("不同焦点", "chain/new/distinct.json")],
    "corrected": [("字段更正", "chain/new/edit.png"), ("初次签发", "chain/new/eight.md"),
                  ("更正后首屏", "chain/new/corrected.png")],
    "reissue": [("订正前月报", "chain/new/month.md"), ("重签首屏", "chain/new/reissue.png")],
    "complex": [("分布证据", "web/new/complex/month-390/distribution.png")],
    "A": [("分布证据", "web/new/baseline/month-390/distribution.png")],
    "hard": [("限定及缺失", "month/reports/new/mixed.md")],
}


def link(name, path):
    assert (HERE / path).is_file(), path
    return f'<a href="{path}" target="_blank" rel="noopener">{escape(name)} ↗</a>'


def pane(key, shot, stage):
    new = stage == "new"
    label = "4.28 · 修后" if new else "4.27 · 修前"
    picture = f"web/{stage}/{shot}.png" if shot else ""
    if key == "pre":
        folder = f"pre/{'after' if new else 'before'}/eight-390"
        raw = f"{folder}/signed.txt"
        picture = f"{folder}/first.png"
        core = (HERE / folder / "visible.txt").read_text().strip()
    else:
        group = "month/reports" if (HERE / f"month/reports/new/{key}.md").exists() else "chain"
        raw = f"{group}/{stage}/{key}.md"
        lines = (HERE / raw).read_text().splitlines()
        first = next(i for i, v in enumerate(lines) if v.startswith(("## 本周判断", "## 本月判断")))
        stop = lines.index("## 下一步", first) + 5
        core = "\n".join(lines[first:stop]).strip()
    text = "".join(f"<h4>{escape(p[3:])}</h4>" if p.startswith("## ") else f"<p>{escape(p)}</p>"
                   for p in core.split("\n\n"))
    image = ""
    if picture:
        image = (f'<details><summary>展开产品截图</summary><img alt="{label}产品实测" src="{picture}">'
                 f'{link("原尺寸", picture)}</details>')
    return f'<article class="{stage}"><h3>{label}</h3>{text}{link("签发全文", raw)}{image}</article>'


def build():
    options, panels = [], []
    for n, (key, title, data, scope, trace, shot) in enumerate(CASES, 1):
        options.append(f'<option value="{key}">{n:02d}　{title}</option>')
        record = ("month/input.json" if (HERE / f"month/reports/new/{key}.md").exists() else
                  "pre/after/eight-390/result.json" if key == "pre" else
                  "chain/new/journey.json" if key in ("corrected", "reissue", "second") else
                  "recompute.json" if key == "m01-month" else "chain/new/receipts.json")
        extra = [("输入或回执", record), *EXTRA.get(key, [])]
        panels.append(f"""<section id="{key}" {'hidden' if n > 1 else ''}>
<h2>{title}</h2><div class="context"><b>合成输入</b>　{data}<br><b>判断边界</b>　{scope}
<br><b>如何核对</b>　{trace}</div>
<div class="links">{''.join(link(*v) for v in extra)}</div>
<div class="pair">{pane(key,shot,"old")}{pane(key,shot,"new")}</div></section>""")
    html = (HERE / "template.html").read_text()
    (HERE / "index.html").write_text(html.replace("OPTIONS", "".join(options)).replace("PANELS", "".join(panels)))


if __name__ == "__main__":
    build()
