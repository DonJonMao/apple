"""Build a standalone evidence index. Text is copied from the signed receipts."""

from html import escape

from audit import AFTER, BEFORE, FILLED, OMIT, ROOT, SKIP, get

names = {
    OMIT: "每周签发，最后一次漏记休息",
    SKIP: "同一训练史，跳过两份中间周报",
    FILLED: "三场都手记 185 秒，次数先升后落",
    "fall_after_gain_no_intermediate_week": "连续手记，先升后落，跳过两份周报",
    "always_blank": "休息全空，次数连续增加",
    "all_blank_fall": "休息全空，次数先升后落",
    "consistently_filled": "都记了 185 秒，次数连续增加",
    "filled_no_intermediate_week": "都记了 185 秒，连续增加，跳过两份周报",
    "fill_then_omit": "前两次 185 秒，次数连续增加",
    "rir_alone": "余力从 2 次变为连续三场 0 次",
    "rise_then_hold": "从 8 次回升，随后三场均 10 次",
}
short_names = {
    "blank": "两次都未填休息",
    "now180": "本次才记，180 秒",
    "now185": "本次才记，185 秒",
    "before180": "上次 180 秒，本次未填",
    "both180": "两次都手记 180 秒",
    "changed185": "两端手记 180、185 秒",
    "same_value_different_method": "手记和计时器都为 180 秒",
    "rir_and_rest": "本次手记 185 秒，余力降至 0",
    "rir_only": "只改余力，休息未填",
    "front65": "前面的平板改为 65 kg",
    "front50": "前面的平板改为 50 kg × 6",
    "rebound_lost": "8→10→8，回升后又回落",
    "rebound_held": "8→10→10，回升后持平",
    "rebound_again": "8→10→8→10，回落后再回升",
}
versions = [(BEFORE, "修前 · 4.21"), (AFTER, "修后 · 4.22")]
html = [
    """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>从上次到这次 · HealthZIP 4.22</title>
<style>
:root{color-scheme:light dark;--bg:#f3f7fb;--ink:#172f43;--accent:#006b65;--card:white;--rule:#d0dce5}
@media(prefers-color-scheme:dark){:root{--bg:#101c29;--ink:#ecf2fa;--accent:#75eddb;--card:#182b3a;--rule:#486070}}
body{margin:0 auto;padding:1rem;max-width:64rem;font:1rem/1.55 system-ui,sans-serif;color:var(--ink);background:var(--bg);overflow-wrap:anywhere}
h1,h2,h3,p{margin:.6rem 0}h2{margin-top:1.8rem}h3{font-size:1rem;color:var(--accent)}
nav{display:flex;flex-wrap:wrap;gap:.3rem 1rem;align-items:center}
a{color:var(--accent);text-underline-offset:.17em}
:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.7rem}
article,details{background:var(--card);padding:.85rem;border:1px solid var(--rule);border-radius:1rem;margin:.5rem 0}
details article{border-width:1px 0 0;padding:.5rem;border-radius:0}
summary{min-height:2rem;cursor:pointer;font-weight:600}
select{font:inherit;border-radius:.6rem;border:1px solid var(--rule);min-height:44px;padding:.3rem;background:var(--card);color:inherit;max-width:100%}
img{max-width:100%;height:auto;display:block;margin:0 auto}
label{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}
q{display:block;margin:.25rem 0 .85rem}q:before,q:after{content:none}
@media(max-width:680px){.pair{grid-template-columns:1fr}body{padding:.7rem}h1{font-size:1.45rem}}
</style><main><h1>上斜卧推，最近少 2 次，较旧点多 1 次</h1>
<p>平板三场都是 11 次。上斜每只 20 kg，第 1 组从 11 月 25 日的 8 次，到 12 月的 10、11、9 次。前两次休息都手记 185 秒，最后一次是否填写决定了能否在 12 月内单独比较。</p>
<nav><a href="#ui">实际首屏</a><a href="#chain">11 条训练史</a><a href="#short">14 组短对照</a><a href="README.md">复跑说明</a><a href="audit.json">跨版本核对</a><a href="before/check.log">修前失败</a><a href="after/check.log">修后结果</a></nav>
<h2 id="ui">同一份 11 月底合成库，分别签发</h2>
<p>以下是 Chromium 在真实历史入口的截图。切换案例、报告和尺寸查看实测首屏，点击图片放大。原组链接为该次实点后的界面，服务原文和工作台回执分别保存。</p>
<nav><label>输入<select id="branch">"""
]
html.extend(f'<option value="{case}">{names[case]}</option>' for case in (OMIT, SKIP, FILLED))
html.append("""</select></label>
<label>报告<select id="period"><option value="week">周报</option><option value="month">月报</option></select></label>
<label>视口<select id="width"><option value="390">390 × 844</option><option value="1440">1440 × 900</option><option value="320">320 × 844</option><option value="320-150">320 × 844 · 150%</option></select></label></nav><div class="pair">""")
for key, title in versions:
    item = f"browser-{key.name}/{OMIT}/week"
    more = (
        f'<a data-file="question.png" href="{item}/question.png">旧问题的 4 组</a><a id="recent" href="{item}/recent.png">最近两组</a>'
        if key == AFTER
        else ""
    )
    html.append(f'''<article data-side="{key.name}"><h3>{title}</h3>
<a data-pic href="{item}/390.png"><img src="{item}/390.png" alt="{title}首屏"></a>
<nav><a data-file="download.md" href="{item}/download.md">下载原文</a><a data-file="screen.txt" href="{item}/screen.txt">屏幕文字</a><a data-file="raw.json" href="{item}/raw.json">实绩</a>
<a class="ledger" href="browser-{key.name}/{OMIT}/browser.json">实测回执</a>{more}</nav></article>''')
html.append("""</div>
<script>
const value=id=>document.getElementById(id).value;
function change(){
 const period=value('period');
 for(const card of document.querySelectorAll('[data-side]')){
  const root='browser-'+card.dataset.side+'/'+value('branch');
  const dir=root+'/'+period+'/';
  const img=dir+value('width')+'.png';
  card.querySelector('img').src=img;
  card.querySelector('[data-pic]').href=img;
  card.querySelector('.ledger').href=root+'/browser.json';
  for(const a of card.querySelectorAll('[data-file]'))a.href=dir+a.dataset.file;
  const latest=card.querySelector('#recent');
  if(latest){latest.href=dir+(period==='week'?'recent':'track')+'.png';latest.textContent=period==='week'?'最近两组':'12 月三组'}
 }
}
for (const s of document.querySelectorAll('select')) s.addEventListener('change',change);
change();
</script>
<h2 id="chain">签发几份周报，判断会改变吗？</h2>
<p>下面各项摘自原脚本独立运行的签发件。12 月 19 日的练前早于当天实绩，不能用来验证当晚的建议。12 月月报截至 20 日，实际覆盖至 19 日。</p>""")
for i, (case, name) in enumerate(names.items()):
    html.append(
        f'<details id="{case}" {"open" if i < 3 else ""}><summary>{name}</summary><div class="pair">'
    )
    for folder, title in versions:
        path = folder / "chain" / case
        t = get(path / "timeline.json")
        last = t[-1]
        month = get(path / "month.json")
        ref = last["question"]["followup"]
        files = "".join(
            f'<a href="{f.relative_to(ROOT)}">{f.stem} 周报</a>'
            for f in sorted(path.glob("2026*.md"))
        )
        html.append(f'''<article><h3>{title}</h3>
<p>原问题从 {ref["from_date"]} 的 {ref["before"]:g} 次开始。本报告新增 {len(ref["points"])} 组上斜。</p>
<b>周报</b><q>{escape(last["brief"]["finding"])}</q>
<b>下一步</b><q>{escape(last["brief"]["action"])}</q>
<b>月报</b><q>{escape(month["finding"])}</q>
<b>12 月 19 日练前</b><q>{escape(last["before"]["action"])}</q>
<nav><a href="{path.relative_to(ROOT)}/timeline.json">3 次练前与原组</a>{files}<a href="{path.relative_to(ROOT)}/month.md">月报原文</a></nav></article>''')
    html.append("</div></details>")
html.append(
    '<h2 id="short">改变一次填写，下一场会看到什么？</h2><p>11 月 25 日上斜完成 8 次、自报余力 2 次。12 月 8 日开场先录平板。下列练前提示来自新训练开始后、第一组实填前。</p>'
)
for case, name in short_names.items():
    html.append(f'<details id="{case}"><summary>{name}</summary><div class="pair">')
    for folder, title in versions:
        path = folder / "follow" / case
        d = get(path.with_suffix(".json"))
        html.append(f'''<article><h3>{title}</h3><b>周报</b><q>{escape(d["week"]["finding"])}</q>
<b>下一步</b><q>{escape(d["week"]["action"])}</q><b>下次练前</b><q>{escape(d["pre"]["action"])}</q>
<nav><a href="{path.relative_to(ROOT)}.json">输入、原组与练前</a><a href="{path.relative_to(ROOT)}.md">周报原文</a></nav></article>''')
    html.append("</div></details>")
html.append("""</main><p><a href="#ui">回到首屏</a></p><script>
function expand(){const el=document.getElementById(location.hash.slice(1));if(el?.tagName==='DETAILS'){el.open=true;el.scrollIntoView()}}
addEventListener('hashchange',expand);expand();</script></html>""")
(ROOT / "index.html").write_text("\n".join(html))
