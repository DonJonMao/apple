"""Record time from the Generate click, with independent frozen byte checks."""
import os,sys
from pathlib import Path

import monthly_report_v3_browser as web
web.CHROMIUM=Path(os.environ["CHROME"])
file=Path.cwd()/"tools/decision_replay_419.py"
source=file.read_text()
anchor='                    data["generated"] = screen(page, out, "generated")'
assert source.count(anchor)==1
code=source.replace(anchor,'''                    page.locator(".hz-headline").first.wait_for(state="visible")
                    data["click_to_visible_facts_s"] = perf_counter()-started
                    download=page.get_by_role("button",name=__import__("re").compile(r"^下载(这份复盘|身体与力量联合报告)$"))
                    download.wait_for(state="visible")
                    assert download.is_enabled()
                    data["click_to_enabled_download_s"] = perf_counter()-started
''' + anchor)
sys.argv=[str(file),"generate",sys.argv[1],"--cases","W02","M01","M06","failure"]
exec(compile(code,str(file),'exec'),{'__name__':'__main__','__file__':str(file)})
