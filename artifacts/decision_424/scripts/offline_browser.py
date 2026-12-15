"""Exercise file:// pages in an offline Chromium context. Write only outside the validation copy."""
from pathlib import Path
import json, os, sys, hashlib
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
cases = json.loads((root/"cases.json").read_bytes())
results = []
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"),headless=True)
    for width, theme in [(390, "light"), (1440, "dark"), (320, "light")]:
        ctx = browser.new_context(offline=True, viewport={"width":width,"height":900 if width>390 else 844},
                                  color_scheme=theme, locale="zh-CN")
        errors, outside = [], []
        ctx.on("request",lambda req: outside.append(req.url) if req.url.startswith(("http:","https:")) else None)
        p = ctx.new_page()
        p.set_default_timeout(7000)
        p.on("pageerror",lambda err: errors.append(str(err)))
        p.goto((root/"index.html").as_uri())
        assert p.locator("h1").inner_text()==cases[4]["title"],errors
        p.screenshot(path=out/f"home-{width}.png")
        count=0
        for idx, item in enumerate(cases):
            if idx==10:
                p.locator("#mode button").last.click()
            if width>390:
                p.locator("#entries button").nth(idx if idx<10 else idx-10).click()
            else:
                p.locator("#choose").select_option(index=idx if idx<10 else idx-10)
            assert p.url.endswith("#"+item["id"]) and p.locator("h1").inner_text()==item["title"]
            for link in p.locator("#links a").evaluate_all("els=>els.map(e=>e.getAttribute('href'))"):
                assert (root/link).is_file(),link
            if idx>=10:
                p.locator("#more summary").click()
                assert item['control'] in p.locator("#controls").inner_text()
            if idx in (0,10):
                for button_index in [1,2,0]:
                    p.locator("#compare button").nth(button_index).click()
                    assert p.locator("#shots img").count()==(1 if button_index else 2)
            for n, (label, widths) in enumerate(item['steps']):
                if width!=1440 and n not in {0,len(item['steps'])-1}:continue
                if width>390:
                    p.locator("#steps button").nth(n).click()
                else:
                    p.locator("#step-picker").select_option(index=n)
                for w, images in widths.items():
                    if width!=1440 and w!=str(width) and (str(width) in widths or w!='390'):continue
                    p.locator("#width button").filter(has_text=w).click()
                    pics=p.locator("#shots img")
                    assert pics.count()==2
                    state=pics.evaluate_all("""async nodes=>{await Promise.all(nodes.map(n=>n.decode()));
                         return nodes.map(n=>[n.getAttribute('src'),n.naturalWidth])}""")
                    assert state==[[path,int(w)] for path,_ in images],state
                    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),(width,item['id'],label)
                    count+=1
            if item['id']=="17":
                p.evaluate("window.scrollTo(0,0)")
                p.screenshot(path=out/f"design-{width}.png")
        for doc in ("acceptance","review","replay","rollback"):
            p.locator('a[href="'+doc+'.html"]').click()
            assert p.locator('article h1').count()==1
            assert p.locator('article').inner_text()[:12] in (root/(doc+".md")).read_text()
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), (doc,width)
            if doc=="acceptance":
                assert p.locator('article h3').count()>=20
                p.screenshot(path=out/f"acceptance-{width}.png")
            if width<850:p.locator("summary").click()
            p.locator("details a").last.click()
            assert "#part-" in p.url and p.evaluate("scrollY>0")
            p.locator('a.to-top').click()
            p.locator('nav a').first.click()
        p.locator('a[href="library.html"]').click()
        p.locator("#doc option").first.wait_for(state="attached",timeout=20000)
        total=p.locator("#doc option").count()
        assert total>0
        for path in ["after/J/rebound/390/month.md","free/E/new-month.md","compat/417/reopened/M01/report.md"]:
            p.locator("#q").fill(path)
            assert p.locator("#raw").get_attribute("href")==path
            assert p.locator("#body").text_content()==(root/path).read_text()
            assert hashlib.sha256((root/path).read_bytes()).hexdigest() in p.locator('#sha').inner_text()
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        p.locator("#q").fill("不应匹配的搜索项424-ZZ")
        assert p.locator("#raw").is_hidden()
        p.locator("#q").fill("")
        assert p.locator("#doc option").count()==total
        p.locator("#doc").select_option(index=1)
        selected=p.locator('#raw').get_attribute('href')
        p.reload()
        assert p.locator('#raw').get_attribute('href')==selected
        p.locator("header a").first.click()
        for period, key in [("week",".hz-week-row"),("month",".hz-track")]:
            p.locator(f'a[href="after/visual/A/{period}/replay.html"]').click()
            p.locator(key).first.click()
            dialog=p.locator('dialog[open]')
            dialog.wait_for()
            assert dialog.locator('[data-ref]').count()>=2
            p.keyboard.press("Escape")
            dialog.wait_for(state="hidden")
            p.locator("nav button").first.click()
            assert p.locator('nav').get_attribute('data-hz-theme')=='dark'
            p.locator("nav a").first.click()
            assert p.locator("h1").inner_text()==cases[4]['title']
        assert not errors and not outside, (errors,outside)
        results.append(dict(width=width,theme=theme,browser=browser.version,offline=True,entries=len(cases),
                     pairs_checked=count,raw_documents=total,readable_guides=4,report_dialogs=2,external_requests=outside,errors=errors))
        print(results[-1],flush=True)
        ctx.close()
    browser.close()
(out/'result.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
