"""Reproduce with Chromium and a working clone on sys.path, no production inputs."""
from pathlib import Path
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
import os,json
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck,isolated_app
from options import seed,Repository

def record(browser,root,out,name,kwargs):
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        db=folder/".local/healthzip.sqlite3"
        with chdir(folder),closing(Repository(db)) as repo:
            inst,prev=seed(repo,folder,**kwargs)
        session=str(inst['session_id'])
        targets=[s["set_uuid"] for s in inst['sets']]
        sources=[s["set_uuid"] for s in prev]
        with isolated_app(root,folder) as base:
            context=browser.new_context(viewport={"width":390,"height":844})
            context.route("http**/*",lambda r: r.continue_() if r.request.url.startswith(base+"/") else r.abort())
            page=context.new_page()
            page.set_default_timeout(10000)
            c=BrowserCheck(page,db,out)
            try:
                page.goto(base+"/?workspace=strength")
                c.wait(lambda:c.action("open-session",session).first.is_visible(),"active session")
                c.click("open-session",session)
                c.wait(lambda:c.testid("session-review").get_attribute("data-review-status")=="ready")
                result=dict(scenario=name,inputs=kwargs,targets=targets,sources=sources,summary=c.testid("today-reading").inner_text(),has_shortcut=c.action("view-review-options").count(),version=browser.version)
                def plans():
                    return c.service_read(lambda svc:[{k:svc.get_set(s)[k] for k in ("revision","planned","completion_state","load_value","reps")} for s in targets])
                c.screenshot("summary.png")
                result["before"]=plans()
                entry="view-review-options" if name in {"last_met_only","same_trial","reduced_load","above_candidate"} and result["has_shortcut"] else "advice"
                result['entry']=entry
                c.click(entry,inst["id"])
                c.wait(lambda:c.action("apply-review-option").count() or c.testid("no-numeric-option").count())
                result["advice"]=c.frame.locator("#app").inner_text()
                result["cards"]=[]
                c.screenshot("advice.png")
                for card in c.frame.locator("[data-candidate-id]").all():
                    result["cards"].append(dict(source=sources.index(card.get_attribute("data-source-id"))+1,target=targets.index(card.locator("button").get_attribute("data-id"))+1,text=card.inner_text()))
                assert result['before']==plans()
                if result["cards"]:
                    opts=c.action("apply-review-option")
                    selected=next((i for i,item in enumerate(result["cards"]) if item['source']!=item['target']),0)
                    result["selected"]=selected
                    opts.nth(selected).scroll_into_view_if_needed()
                    c.screenshot("confirm.png")
                    opts.nth(selected).click()
                    c.idle()
                    result["status"]=c.frame.locator("#app").get_attribute("data-last-receipt-status")
                    result["after"]=plans()
                    result["adoptions"]=c.service_read(lambda svc:[json.loads(r["result_json"])['adoption'] for r in svc.repo.rows("SELECT result_json FROM training_event WHERE action='apply_session_review_option' AND status='applied'")])
                (out/"ui.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
                print(name,result["status"] if "status" in result else "no choices",result["has_shortcut"],result["cards"],flush=True)
            except Exception:
                (out/"failure.txt").write_text((folder/"synthetic-streamlit.log").read_text()+page.locator("body").inner_text())
                raise
            finally:
                context.close()

if __name__=="__main__":
    root=Path(os.environ.get("ROOT",Path.cwd())).resolve()
    results=json.loads((Path(__file__).resolve().parent/"options.json").read_text())
    with sync_playwright() as api:
        browser=api.chromium.launch(executable_path=os.environ.get("CHROME","/usr/bin/chromium"),headless=True,args=["--no-sandbox"])
        for name in ["last_met_only","first_met_only","sore","same_trial","above_candidate","reduced_load","normal","unlicensed","no_upper"]:
            record(browser,root,Path.cwd()/"ui"/name,name,results[name]['inputs'])
        browser.close()
