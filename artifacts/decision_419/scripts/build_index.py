"""Build a file:// gallery. Only names and signed overview text are inlined."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = {}
LABELS = dict(
    load="平板换重，上斜仍可比", ordinary="未声明部位", category="只选类别", exercise="按动作声明",
    session="按场次声明", mixed="混合归属", partial="同动作部分归属", free="自由录入", single="只有一个起点",
    no_protocol="没有协议", history="仅有历史", warmup="热身后的首个工作组", body="只有身体记录",
    plan1="12 月 1 日看所选计划", plan12="12 月 12 日看所选计划", order_plan="计划恢复原顺序",
    turn="回到 16 日水平", drop="连续回落", rebound="回升但未到高点", rise="同向改善", steady="全部持平",
    short="只能比较两次", interrupted="中间更改条件", split="方向相反", within="周内先升后降",
    unrelated="单项换重", flat="身体记录对照", W01="不完整周的同期差", W02="最近少 2 次，同期低 3 次",
    W03="同周两场", W04="一升一降", W05="后置后再比较", W06="胸和背分别训练",
    W07="只有历史实绩", W08="历史来源核对", W09="空库", W10="首次工作组",
    W11="练前心率", W12="缺少身体对照", M01="月内先升后降", M04="两个动作方向相反", M06="换序前后分开",
    rise32="都提高，覆盖不同", down32="都回落，覆盖不同", opposing="一升一降一平", diverge="签过周报的三组平板",
    only_first="只更新首组", first="还没有实绩", both="周报与月报同时存在", revised="订正旧实绩",
    backfill="补录过去", ineligible="原组失去资格", late_report="开场后才签发", sleep225="主睡眠 225 分钟",
    sleep480="主睡眠 480 分钟", sleep_missing="当天主睡眠缺失", failure="解释等待与失败",
)
LABELS["diverge-plain"] = "未签周报的三组平板"
VIEWS = {"history-390":"手机 390", "review-390":"手机 390", "history-1440":"桌面 1440",
         "review-1440":"桌面 1440", "history-320":"窄屏 320", "review-320":"窄屏 320",
         "history-320-150":"320 · 字号 150%", "review-390-150":"390 · 字号 150%", "generated":"生成结果",
         "entry":"生成入口", "finding":"原组", "body":"身体配对", "other-end":"配对另一端", "action":"行动依据",
         "record":"点击后落点", "inline-上斜":"点上斜", "inline-平板":"点平板", "inline-夹胸":"点夹胸",
         "failed":"解释失败", "pending":"等待解释", "390-pending":"等待解释", "390-failed":"解释失败"}


def add(key, group, title, paths, extra=None):
    sides = []
    for i, name in enumerate(paths):
        folder = ROOT/name
        pics = {k:k+".png" for k in VIEWS if (folder/(k+".png")).exists()}
        if key == "failure" and i:
            pics = {k: "390-"+k+".png" for k in ("pending", "failed",)} | {"entry":"entry.png"}
        if key == "failure" and not i:
            pics = {k: k+".png" for k in ("pending","failed","entry")}
        summary = ""
        if (folder/"review.txt").exists():
            summary = (folder/"review.txt").read_text()
        elif (folder/"signature.json").exists():
            brief = (json.loads((folder/"signature.json").read_text()).get("observation_summary") or {}).get("brief")
            if brief:
                summary = "\n\n".join(v for v in brief.values() if v)
        paths_here = [str(p.relative_to(ROOT)) for p in sorted(folder.rglob("*")) if p.is_file()]
        for part in extra[i] if extra else []:
            paths_here += [str(p.relative_to(ROOT)) for p in sorted((ROOT/part).glob("*")) if p.is_file()]
        assert pics and all((folder/img).exists() for img in pics.values()), name
        sides.append(dict(folder=name+"/",pics=pics,summary=summary,files=paths_here))
    CASES[key] = dict(group=group,title=title,sides=sides)


for folder, title in [("holdout","划船与下拉"), ("arms","四组弯举"), ("independent","跨年后蹲")]:
    for section,label in [("week","周报"), ("month","月报"), ("training","训前与落点")]:
        paths = [folder+"/"+phase for phase in ("before","final" if folder=="independent" else "after")]
        add(folder+"-"+section, "连续决策", title+" · "+label,
            [path+"/"+section for path in paths], [[path] for path in paths])
for key, title in LABELS.items():
    if (ROOT/"before/web"/key).is_dir():
        add(key, "月报" if key.startswith("M") else "周报", title+" · "+key,
            [v+"/web/"+key for v in ("before","after")],[[v+"/sign/"+key] for v in ("before","after")])
    elif (ROOT/"before/training"/key).is_dir():
        add("today-"+key, "训前", title+" · "+key,[v+"/training/"+key for v in ("before","after")])
assert len(CASES)==66
add("failure", "生成与解释", "普通周报 · 手机解释失败", ["before/entry/failure-390","after/web/failure"])
for key in ("ordinary","load","M01","failure"):
    add("entry-"+key, "生成与解释", "桌面 · "+LABELS[key], [v+"/entry/"+key+"-1440" for v in ("before","after")])
for version in ("417","418"):
    for key in ("ordinary","W02","M01"):
        add(version+"-"+key,"旧报告", "4."+version[1:]+" 原签发 · "+LABELS[key],
            ["compat/"+version+"/"+v+"/"+key for v in ("old","new")])

files = sorted(str(f.relative_to(ROOT)) for f in ROOT.rglob("*")
               if f.is_file() and f.name not in ("SHA256SUMS","index.html") and "__pycache__" not in str(f))
data = json.dumps([CASES, VIEWS, files], ensure_ascii=False, separators=(",",":")).replace("<",r"\u003c")
template = (ROOT/"scripts/gallery.template").read_text()
(ROOT/"index.html").write_text(template.replace("INLINE_DATA",data))
print(len(CASES), "comparisons,", len(files), "searchable files")
