"""Render local Markdown with Python-Markdown 3.4.1. Reading needs no server or dependency."""
import html
import re
from pathlib import Path
import markdown

root=Path(__file__).resolve().parents[1]
docs={'acceptance':'验收报告','review':'体验审阅','replay':'复核命令','rollback':'回滚说明'}
css="""
:root {color-scheme:light dark;--bg:#f0f7f8;--card:white;--ink:#10283c;--link:#00655c;--muted:#3e6174;--line:#c2d5dc;--soft:#e4f2f0;--glass:#f7fcfcf2}
@media(prefers-color-scheme:dark){:root{--bg:#0d1b28;--ink:#e5eef9;--card:#112536;--link:#71ecd8;--muted:#b0c8db;--line:#36596d;--soft:#193d46;--glass:#0d1b28f5}}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--bg);font:16px/1.8 system-ui,"Noto Sans CJK SC",sans-serif;overflow-wrap:anywhere}
a{color:var(--link);text-underline-offset:.22em}a:focus-visible,summary:focus-visible{outline:3px solid var(--link);outline-offset:2px}
header{border-bottom:1px solid var(--line);background:var(--glass);backdrop-filter:blur(22px)}
nav{display:flex;gap:0 1.1rem;align-items:center;flex-wrap:wrap;width:min(96%,1140px);margin:auto;padding:.7rem 1rem}
nav a,nav b{padding:.5rem 0}nav b{color:var(--ink)}main{max-width:1140px;margin:1.5rem auto 4rem;padding:0 1rem;display:grid;grid-template-columns:14rem minmax(0,1fr);gap:1.6rem;align-items:start}
details{position:sticky;top:18px;max-height:95vh;overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:10px 15px}
details summary{cursor:pointer;font-weight:700;padding:.5em 0}details a{display:block;padding:.5em 0}article{background:var(--card);padding:clamp(1rem,3vw,2.5rem);border:1px solid var(--line);border-radius:22px}
h1,h2,h3{line-height:1.5;text-wrap:pretty;scroll-margin-top:1rem}h1{font-size:1.75rem;margin:0 0 1rem}h2{font-size:1.4rem;margin:2rem 0 1rem;padding-top:1.1rem;border-top:1px solid var(--line)}h3{font-size:1.12rem;color:var(--link);padding:.8rem 1rem;border-radius:1rem;background:var(--soft);margin:1.5rem 0 .65rem}
ol,ul{padding-left:1.6rem}li+li{margin-top:.65rem}p{margin:.82rem 0}pre{padding:1rem;border-radius:12px;overflow:auto;background:var(--bg);font-size:.9rem}code{font-size:.93em;line-height:1.6}
table{border-collapse:collapse;width:100%}th,td{padding:.65rem .7rem;border:1px solid var(--line);text-align:left;vertical-align:top}th{background:var(--soft)}td:first-child{font-weight:600;min-width:6.5rem}.to-top{display:block;margin-top:2rem}
@media(max-width:850px){main{display:block;margin:1rem auto;padding:0 .7rem}details{position:static;max-height:none;margin-bottom:1rem}nav{gap:0 .9rem;padding:.5rem}h1{font-size:1.48rem}h2{font-size:1.2rem}}
@media(max-width:620px){table,tbody,tr,td{display:block;min-width:0}thead{display:none}tr{border:1px solid var(--line);border-radius:14px;margin:1rem 0;overflow:hidden}td{border:none;padding:.65rem}td+td{border-top:1px solid var(--line)}td:first-child{background:var(--soft)}td:before{content:attr(data-heading);color:var(--muted);display:block;font-size:.92em;text-align:left;font-weight:500}}
@media print{header,details,.to-top{display:none}main{display:block}article{border:0;padding:0}pre{white-space:pre-wrap}}
"""
def rows(m):
    headers=[re.sub('<.*?>','',t) for t in re.findall(r'<th\b[^>]*>(.*?)</th>',m.group(),re.S) if '<tr>' not in t]
    def row(tr):
        h=iter(headers)
        return re.sub('<td(.*?)>',lambda t:'<td data-heading="'+html.escape(next(h))+'"'+t[1]+'>',tr.group())
    return re.sub(r'<tr>.*?</tr>',row,m.group(),flags=re.S)
for key,label in docs.items():
    links=''.join(f'<b aria-current="page">{name}</b>' if k==key else f'<a href="{k}.html">{name}</a>' for k,name in docs.items())
    text=(root/(key+'.md')).read_text()
    body=markdown.markdown(text,extensions=['extra','sane_lists'])
    for k in docs:body=body.replace(f'href="{k}.md"',f'href="{k}.html"')
    toc=[]
    def section(match):
        anchor='part-'+str(len(toc)+1)
        toc.append(f'<a href="#{anchor}">{match[1]}</a>')
        return f'<h2 id="{anchor}">{match[1]}</h2>'
    body=re.sub(r'<h2>(.*?)</h2>',section,body)
    body=re.sub(r'<table>.*?</table>',rows,body,flags=re.S)
    (root/(key+'.html')).write_text(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HealthZIP 4.24 · {label}</title><style>{css}</style>
<header id="top"><nav><a href="index.html">← 实测对照</a><a href="library.html">报告原文</a>{links}<a href="{key}.md" download>下载 Markdown 原文</a></nav></header>
<main><details open><summary>本页目录</summary>{''.join(toc)}</details><article>{body}<a class="to-top" href="#top">回到顶部</a></article></main>
<script>if(matchMedia('(max-width:850px)').matches)document.querySelector('details').open=false</script></html>""")
