"""Physical Chromium double click of one enabled plan button. Uses its own test store."""
from ui import counts, record, sync_playwright, state

def double(check,out,instance,targets,sources,result,name,context,db,base,sid):
    result["before"]=counts(check,targets)
    target=targets[0]
    check.fill_row(target, load="57.5", quantity="9", rir="1")
    check.click("view-review-options",instance)
    button=check.action("apply-review-option",target).first
    button.scroll_into_view_if_needed()
    check.screenshot("before.png")
    button.dblclick(delay=40)
    check.idle()
    state(check,"stale")
    check.page.wait_for_timeout(500)
    result["after"]=counts(check,targets)
    check.screenshot("after.png")
    current=result["after"]["sets"][0]
    assert result["after"]["updates"]==len(result["after"]["adoptions"])==1
    assert current["planned"]["load_value"]==65
    assert current["planned"]["reps_min"]==current["planned"]["reps_max"]==8
    assert current["reps"] is current["rir"] is current["load_value"] is None

with sync_playwright() as api:
    import os
    browser=api.chromium.launch(executable_path=os.environ["CHROME"],headless=True,args=["--no-sandbox"])
    record(browser,"normal",double)
    browser.close()
