"""Derive 1440 x 900 replay from each matching mobile driver in an empty output directory."""
from pathlib import Path
import shutil
import sys

src,dst=map(Path,sys.argv[1:])
dst.mkdir(parents=True,exist_ok=False)
if (src/'legacy.json').is_file():shutil.copy(src/'legacy.json',dst/'legacy.json')
text=(src/'isolate.py').read_text().replace('390x844','1440x900').replace('"width": 390, "height": 844','"width": 1440, "height": 900')
text=text.replace('            def newpage():','''            wire=[]
            def record(route):
                reply = route.fetch()
                wire.append({"request":route.request.post_data_json,"status":reply.status,"response":reply.json()})
                (out / "http.json").write_text(json.dumps(wire,ensure_ascii=False,indent=2))
                route.fulfill(response=reply)

            def newpage():''')
text=text.replace('                p = ctx.new_page()', '''                ctx.route("**/v1/training/events", record)
                p = ctx.new_page()''')
text=text.replace('                p.screenshot(path=out / (name + ".png"), full_page=True)', '''                p.screenshot(path=out / (name + ".png"), full_page=True,mask=[p.locator("#token")])
                p.screenshot(path=out / (name + "-viewport.png"),mask=[p.locator("#token")])''')
text=text.replace('                    "server": server(),','''                    "server": server(),
                    "http_through": len(wire),''')
assert 'ctx.route(' in text and '1440x900' in text
(dst/'isolate.py').write_text(text)
