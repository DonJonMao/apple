"""Inspect file URLs after extraction. No network or HTTP server required."""
from pathlib import Path
import json,os,sys
from urllib.parse import urlparse,unquote
from html.parser import HTMLParser
from playwright.sync_api import sync_playwright
root=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve(); out.mkdir(parents=True,exist_ok=True)
evidence=json.loads((root/'cases.json').read_text())
errors=[];remote=[];checks=dict(offline=True,links=0,buttons=0,images=0,html=0,cases=0)
def require(p):
    if p.startswith('#') or p.startswith('data:'):return
    target=urlparse(p)
    assert not target.scheme or target.scheme=='file',p
    path=Path(unquote(target.path)).resolve()
    assert path.is_file() and path.is_relative_to(root),p
    checks['links']+=1
class Scan(HTMLParser):
    def handle_starttag(self,tag,attrs):
        src=dict(attrs).get('src' if tag in ('img','script') else 'href')
        if tag in ('img','script','a','link') and src and not src.startswith(('#','data:')):
            require((self.folder/unquote(src.split('#')[0])).as_uri())
for f in [root/'index.html',root/'library.html',root/'layout/index.html',*root.glob('read/*.html'),*root.glob('**/replay.html')]:
    parser=Scan();parser.folder=f.parent;parser.feed(f.read_text());checks['html']+=1
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
    c=b.new_context(viewport=dict(width=390,height=844),offline=True)
    p=c.new_page()
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.on('request',lambda r:remote.append(r.url) if r.url.startswith(('http:','https:')) else None)
    p.set_default_timeout(5500)
    def load(path):p.goto((root/path).as_uri(),wait_until='load')
    def fit():
        assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),p.url
    load('index.html');fit()
    p.screenshot(path=out/'home.png')
    assert p.locator('article').count()==15
    checks['version']=b.version
    for row in evidence:
        id=row['id']
        card=p.locator('#item'+id)
        p.locator('#jump').select_option('item'+id)
        for side in ['before','after']:
            toggle=card.locator('button.'+side)
            toggle.click();checks['buttons']+=1
            assert toggle.get_attribute('aria-pressed')=='true'
            assert row[side] in card.locator('.lead').inner_text()
            shots=card.locator('.shots button')
            for j in range(shots.count()):
                btn=shots.nth(j)
                # Activate each real gallery control via the keyboard. Pan the actual image into view.
                btn.focus();p.keyboard.press('Enter')
                img=card.locator('img')
                img.scroll_into_view_if_needed()
                img.evaluate('e=>e.decode()')
                assert img.evaluate('e=>e.naturalWidth>200') and btn.get_attribute('aria-pressed')=='true'
                checks['images']+=1;checks['buttons']+=1
            fit()
            for url in card.locator('a').evaluate_all('els=>els.map(a=>a.href)'):require(url)
        card.locator('.shots button').first.click()
        card.evaluate('e=>e.scrollIntoView()')
        if id in ('01','02','03','10','C'):p.screenshot(path=out/(id+'.png'))
        checks['cases']+=1
    for width,zoom in [(320,100),(320,150),(1440,100)]:
        p.set_viewport_size(dict(width=width,height=900 if width==1440 else 844))
        p.evaluate('n=>document.body.style.fontSize=n+"%"',zoom)
        fit()
    p.set_viewport_size(dict(width=390,height=844))
    load('library.html');fit()
    p.locator('input').fill('journey/A/month/download')
    assert p.locator('li:visible').count()>=2
    p.locator('li:visible a').first.click()
    assert p.locator('pre').inner_text().startswith('#')
    fit()
    for name in ['acceptance','review','limits','replay','rollback']:
        load('read/'+name+'.html')
        assert len(p.locator('pre').inner_text())>400
        fit()
    for version in ['before/','']:
        for mode in ['week','month']:
            load(version+'visual/A/'+mode+'/replay.html')
            p.locator('.hz-headline').wait_for()
            if mode=='week':
                p.locator('.hz-toggle button').nth(1).click()
                p.locator('.hz-week-row').first.click()
            else:
                p.locator('[data-date="2026-11-10"]').click()
                p.locator('.hz-pair').first.click()
            p.locator('dialog[open]').wait_for()
            p.keyboard.press('Escape')
            p.locator('dialog[open]').wait_for(state='hidden')
    assert not remote and not errors,(errors,remote)
    checks.update(errors=errors,remote=remote,interactive_reports=4)
    b.close()
(out/'proof.json').write_text(json.dumps(checks,indent=2,ensure_ascii=False))
print(checks)
