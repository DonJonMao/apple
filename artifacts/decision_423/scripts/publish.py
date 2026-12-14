"""Build the static reader without CDN, HTTP server, or model APIs."""
from cases423 import D,details,links,J,text,dump,prepare
from html import escape as h
import csv,hashlib,json
prepare()
def write(path,s):
    p=D/path
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(s,encoding='utf8')
with (D/'scripts/template.csv').open(encoding='utf-8-sig') as fp:
    header,*template=csv.reader(fp)
rows=[]; table=[header]
for (id,title,before,after,reason,control,limit,modules,evidence),item in zip(details,template,strict=True):
    assert item[0]==id
    paths=['src/healthzip/'+n+('' if n.endswith(('.css','.js')) else '.py') for n in modules.split()]
    refs=evidence.split()
    for f in paths:assert (D/'source/files'/f).is_file(),f
    for f in refs:assert (D/f).is_file(),f
    sides=links[id]
    status='已测范围通过'
    if id=='10':status='默认字号通过，大字需滚动'
    if id=='07':status='通过，RMSSD 未单列'
    row=dict(id=id,priority=item[1],title=title,scene=item[2],expected=item[4],before=before,after=after,reason=reason,control=control,
             limit=limit,files=paths,refs=refs,sides=sides,status=status)
    rows.append(row)
    table.append(item[:5]+[status,before,after,' / '.join(refs),sides['before'][0]['path']+' → '+sides['after'][0]['path'],control,limit])
with (D/'acceptance_423.csv').open('w',encoding='utf-8-sig',newline='') as fp:csv.writer(fp).writerows(table)
dump('cases.json',rows)
def basic(title,html,deep=True):
    base='../' if deep else ''
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'''+h(title)+'''</title><style>
    *{box-sizing:border-box}body{font:16px/1.72 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;background:#edf4f7;color:#112b3f;max-width:1020px;margin:auto;padding:0 3% 60px;overflow-wrap:anywhere}
    nav{position:sticky;top:0;display:flex;flex-wrap:wrap;gap:16px;background:#edf4f7f5;backdrop-filter:blur(15px);padding:14px 0}a{color:#085f62;font-weight:600}
    h1{font-size:clamp(22px,4vw,33px);line-height:1.3}pre,section{font:inherit;white-space:pre-wrap;background:white;border:1px solid #d3e1ed;border-radius:20px;padding:clamp(14px,3vw,32px);overflow-wrap:anywhere}
    section{white-space:normal;margin-bottom:12px}h2{font-size:19px}input{width:100%;padding:12px;border-radius:12px;font:inherit;border:1px solid #459896}li{padding:8px 0}small{color:#416074}details{padding:8px}summary{cursor:pointer;font-weight:bold}
    </style><nav><a href="'''+base+'''index.html">← 修前修后对照</a><a href="'''+base+'''library.html">原文库</a></nav><h1>'''+h(title)+'</h1>'+html+'</html>'
def reader(path,custom=None):
    f='read/'+(custom or hashlib.sha256(path.encode()).hexdigest()[:15])+'.html'
    label=path.split('/')[-1]
    content='<p><a href="../'+h(path)+'" download>下载原文件</a>　<small>'+h(path)+'</small></p><pre>'+h(text(path))+'</pre>'
    write(f,basic(label,content))
    return f
library={}
for p in sorted(D.rglob('*.md')):
    path=p.relative_to(D).as_posix()
    if path.startswith(('checks/','scripts/','read/','source/')) or '/initial/' in path or '/intermediate' in path:continue
    if p.name in ('README.md','expected.md','limitations.md','training-review.md','review.md','acceptance.md','replay.md','rollback.md','independent-review.md'):continue
    if len(p.read_bytes())<300:continue
    library[path]=reader(path)
for path,target in [('acceptance.md','acceptance'),('review.md','review'),('replay.md','replay'),('rollback.md','rollback'),('layout/limitations.md','limits')]:
    if (D/path).exists():reader(path,target)
for row in rows:
    for files in row['sides'].values():
        for item in files:
            p=item['path']
            assert (D/p).is_file(),p
            if p.endswith(('.md','.txt','.json')):item['reader']=library.get(p) or reader(p)
write('index.html',text('scripts/index_template.txt').replace('__DATA__',json.dumps(rows,ensure_ascii=False).replace('<','\\u003c')))
labels=dict(before='4.22 基线',after='4.23 报告与训练',train='训练专项',layout='首屏与图表',compat='历史签发',generation='正式生成',explanation='受控解释',visual='原组订正',history='跨周跟进')
parts=['<p>原始 Markdown 按实测目录索引。含同一签发的生成、历史及下载副本，文件数不代表独立样本数。</p><input type="search" placeholder="按路径查找，如 gap_most 或 journey/A" aria-label="查找原文"><p id="count"></p>']
for k,t in labels.items():
    subset=[(p,u) for p,u in library.items() if p.startswith(k+'/')]
    if not subset:continue
    parts.append('<section><details><summary>'+h(t)+'　'+str(len(subset))+' 个文件</summary><ul>')
    for path,u in subset:parts.append('<li><a href="'+u+'">'+h(path)+'</a></li>')
    parts.append('</ul></details></section>')
parts.append("""<script>const search=document.querySelector('input');search.oninput=()=>{let n=0;
for(const d of document.querySelectorAll('details')){let any=false;for(const e of d.querySelectorAll('li')){e.hidden=!e.textContent.toLowerCase().includes(search.value.toLowerCase());if(!e.hidden){any=true;n++}}d.open=any&&search.value.length>0;d.parentNode.hidden=!any}
document.getElementById('count').textContent=n+' 份原始文件'};search.oninput()</script>""")
write('library.html',basic('签发与下载原文库',''.join(parts),False))
print(len(rows),'cases',len(library),'originals')
