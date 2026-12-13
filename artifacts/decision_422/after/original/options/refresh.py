from pathlib import Path
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
import os,json
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck,isolated_app
from options import seed,Repository

def record(browser,root,fixed):
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        db=folder/".local/healthzip.sqlite3"
        with chdir(folder),closing(Repository(db)) as repo:
            inst,_=seed(repo,folder,old_reps=[12],new_loads=[65 if fixed else 60],fixed=fixed)
        session=str(inst['session_id'])
        uid=inst['sets'][0]['set_uuid']
        with isolated_app(root,folder) as base:
            context=browser.new_context(viewport={"width":390,"height":844})
            context.route("http**/*",lambda r: r.continue_() if r.request.url.startswith(base+"/") else r.abort())
            page=context.new_page()
            page.set_default_timeout(10000)
            c=BrowserCheck(page,db,Path.cwd())
            page.goto(base+"/?workspace=strength")
            c.wait(lambda:c.action("open-session",session).first.is_visible(),"active session")
            c.click("open-session",session)
            def state(tag):
                c.wait(lambda:c.testid("session-review").get_attribute("data-review-status")==tag)
            def snap():
                return c.service_read(lambda svc: {k:svc.get_set(uid)[k] for k in ("revision","planned","completion_state","load_value","reps")})
            state("ready")
            results={"start":snap(),"cycles":[]}
            for i in range(3):
                data={"summary":c.testid("today-reading").inner_text()}
                results["cycles"].append(data)
                if not c.action("view-review-options").count(): break
                c.click("view-review-options",inst["id"])
                c.wait(lambda:c.action("apply-review-option").count())
                data["advice"]=c.frame.locator("#app").inner_text()
                c.click("apply-review-option",uid)
                data["status"]=c.frame.locator("#app").get_attribute("data-last-receipt-status")
                data["after"]=snap()
                if data["status"]!="saved": break
                state("stale")
                c.click("refresh-advice")
                state("ready")
            results["adoptions"]=c.service_read(lambda svc:[json.loads(r["result_json"])['adoption'] for r in svc.repo.rows("SELECT result_json FROM training_event WHERE action='apply_session_review_option' AND status='applied'")])
            context.close()
            return results
if __name__=="__main__":
    root=Path(os.environ.get("ROOT",Path.cwd())).resolve()
    with sync_playwright() as api:
        browser=api.chromium.launch(executable_path=os.environ.get("CHROME","/usr/bin/chromium"),headless=True,args=["--no-sandbox"])
        for fixed in (False,True):
            results=record(browser,root,fixed)
            print(fixed, len(results["adoptions"]),[item.get("after") for item in results["cycles"]],flush=True)
            Path("repeat_"+("same" if fixed else "normal")+".json").write_text(json.dumps(results,ensure_ascii=False,indent=2))
        browser.close()
