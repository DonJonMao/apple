"""Reopen an actual post-workout 4.22 signed report using the same checks as the archive matrix."""
from pathlib import Path
import sys,tempfile
from contextlib import chdir
from playwright.sync_api import sync_playwright
import monthly_report_v3_browser as web
from decision_compat_419 import run
d=Path(sys.argv[1]).resolve()
with sync_playwright() as pw,tempfile.TemporaryDirectory() as work,chdir(work):
    browser=web.browser_launch(pw)
    run(browser,Path(work),'next',d/'new',d,d/'old/A')
    browser.close()
print('4.22 next ok')
