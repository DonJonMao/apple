"""Browser utilities. Temporary ledgers and loopback only."""

import os, json, gzip
from pathlib import Path
from contextlib import closing, chdir, contextmanager
from datetime import datetime
from tempfile import TemporaryDirectory
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip import __file__ as product
from strength_workbench_browser_check import BrowserCheck, isolated_app
import monthly_report_v3_browser as web
from training_reader_browser import read_issues
from flow_420_browser import clock_app

ROOT = Path(os.environ["ROOT"]).resolve()
CAPTURE = os.environ.get("HZ_CAPTURE_G") == "1"
MONITOR = """() => {
    const requests=[];
    Object.defineProperty(window,"hzMonitor", {value:requests});
    window.addEventListener('message', e=>{
        const v=e.data?.value;
        if(e.data?.type==='streamlit:setComponentValue'&&
            ['check_session_review_option','apply_session_review_option'].includes(v?.action))
          requests.push(v);
    });
}"""
STORAGE = """() => {
   const state=store=>Object.keys(store).filter(k=>k.startsWith('healthzip.strength.v1:')).map(k=>{
      const v=JSON.parse(store.getItem(k));
      return {drafts:v.drafts,pending:v.pending?.command??null,session:v.session_id};
   });
   return {local:state(localStorage),session:state(sessionStorage)};
}"""
assert Path(product).is_relative_to(ROOT / "src")
print(product, flush=True)
CLOCK = (
    Path(__file__)
    .with_name("repro16.py")
    .read_text()
    .split('QUESTIONNAIRE_CLOCK = """')[1]
    .split('"""')[0]
    + """
from healthzip.training import current
from healthzip.ui import training_page
semantics.datetime = training_page.datetime = current.datetime = Clock
"""
)


def write(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(text.encode()))
    else:
        path.write_text(text)


def db_state(db):
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        return dict(
            events=[
                dict(row)
                for row in repo.rows(
                    "SELECT action,event_id,status,entity_id,recorded_at,payload_json,result_json FROM training_event WHERE action NOT LIKE '%pretraining_review%' AND action NOT LIKE '%session_exercise%' ORDER BY rowid"
                )
            ],
            states=[dict(row) for row in repo.rows("SELECT * FROM subjective_log")],
            versions=[
                dict(row)
                for row in repo.rows(
                    "SELECT * FROM source_revision WHERE table_name='subjective_log'"
                )
            ],
            equipment=[dict(row) for row in repo.rows("SELECT * FROM training_advice_equipment")],
            sessions=[svc.get_session(row["id"]) for row in svc.list_sessions()],
            reports=[
                dict(row)
                for row in repo.rows("SELECT report_id,created_at FROM joint_period_report")
            ],
        )


class Flow(BrowserCheck):
    def clock(self, instant):
        self.at = instant
        (self.folder / "instant.txt").write_text(instant)

    def mark(self, label):
        p = self.page
        p.wait_for_timeout(350)
        errors = self.proof["errors"]
        assert not errors and not p.get_by_test_id("stException").count(), errors
        dims = lambda f: f.evaluate(
            """()=>({client:document.documentElement.clientWidth,width:document.documentElement.scrollWidth,y:window.scrollY,focus:document.activeElement.dataset.set||document.activeElement.tagName})"""
        )
        frames = [f for f in p.frames if "healthzip_strength_workbench" in f.url]
        if frames:
            visible = frames[-1].locator("#app")
            reading = visible.inner_text()
            active = visible.evaluate(
                """e=>({pending:e.dataset.pendingId,status:e.dataset.lastReceiptStatus,id:e.dataset.lastReceiptId})"""
            )
            facts = dims(frames[-1])
        else:
            reading = p.locator("body").inner_text()
            facts = active = {}
        (self.output / (label + ".txt")).write_text(reading)
        p.screenshot(path=self.output / (label + ".png"))
        proof = self.proof["steps"][label] = {
            "at": self.at,
            "page": dims(p),
            "frame": facts,
            "receipt": active,
            "scroll": p.get_by_test_id("stMain").evaluate("el=>el.scrollTop"),
        }
        if CAPTURE and frames:
            proof["requests"] = p.evaluate("window.hzMonitor")
            proof["storage"] = frames[-1].evaluate(STORAGE)
            if label.endswith("-receipt"):
                assert proof["requests"][-1]["id"] == active["id"]
        print(
            self.output.name,
            label,
            reading[:57].replace("\n", " "),
            proof["frame"].get("focus", ""),
            flush=True,
        )
        return reading

    def top(self):
        self.page.get_by_test_id("stMain").evaluate("el=>el.scrollTop=0")
        self.page.wait_for_timeout(180)

    def open(self):
        self.page.goto(self.base)
        self.page.locator("footer.app-footer").wait_for()
        self.page.get_by_role("button", name="开始训练", exact=True).first.click()
        self.wait(lambda: self.testid("strength-home").is_visible())
        self.click("open-plan")
        self.frame.locator("summary").filter(has_text="使用已有计划").click()
        self.frame.get_by_label("已有计划").select_option(label="本次安排")
        self.frame.get_by_role("button", name="开始计划训练").click()
        self.status("ready")
        self.session = self.active()
        self.proof["id"] = self.session["id"]
        write(self.output / "initial.json", self.session)
        self.top()
        self.mark("open")

    def status(self, value):
        self.wait(
            lambda: self.testid("session-review").get_attribute("data-review-status") == value,
            value,
        )
        self.idle()

    def refresh(self):
        self.status("stale")
        self.click("refresh-advice")
        self.status("ready")
        self.top()

    def back(self):
        self.page.get_by_role("button", name="← 返回训练工作台").click()
        self.wait(lambda: self.testid("training-workbench").is_visible())
        self.idle()

    def current_row(self):
        return self.service_read(lambda svc: svc.get_set(self.uid))

    def save_logs(self):
        write(self.output / "receipt.json", self.proof)
        write(self.output / "readback.json.gz", db_state(self.database))
        write(self.output / "reviews.json.gz", read_issues(self.database))


@contextmanager
def app(browser, out, width, seed, stamp):
    out.mkdir(exist_ok=False, parents=True)
    with TemporaryDirectory() as temp, chdir(temp):
        folder = Path(temp)
        db = folder / ".local/healthzip.sqlite3"
        with closing(Repository(db)) as repo:
            data = seed(TrainingService(repo))
        write(out / "seed.json", data)
        script = clock_app(ROOT, folder)
        script.write_text(
            script.read_text()
            .replace("st.session_state.setdefault('review_period','本周')", "")
            .replace("import runpy,importlib", CLOCK + "\nimport runpy,importlib")
        )
        with isolated_app(ROOT, folder, script=script) as base:
            proof = dict(
                width=width, errors=[], console=[], steps={}, remote=[], browser=browser.version
            )
            ctx = browser.new_context(
                viewport={"width": width, "height": 900 if width == 1440 else 844},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                accept_downloads=True,
            )

            def intercept(route):
                if route.request.url.startswith(base + "/"):
                    return route.continue_()
                proof["remote"].append(route.request.url.split("?")[0])
                return route.abort()

            ctx.route("http**/*", intercept)

            def bind(page):
                if CAPTURE:
                    page.add_init_script("(" + MONITOR + ")()")
                page.set_default_timeout(11000)
                page.on("pageerror", lambda e: proof["errors"].append(str(e)))
                page.on(
                    "console",
                    lambda msg: proof["console"].append(msg.text) if msg.type == "error" else None,
                )

            ctx.on("page", bind)

            def other_page():
                other = browser.new_context(
                    viewport={"width": width, "height": 900 if width == 1440 else 844},
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                )
                other.on("page", bind)
                other.route("http**/*", intercept)
                return other.new_page()

            page = ctx.new_page()
            flow = Flow(page, db, out)
            flow.other_page = other_page
            flow.base = base
            flow.folder = folder
            flow.proof = proof
            flow.clock(stamp)
            try:
                yield flow
                assert not proof["errors"] and not proof["remote"]
                assert not page.get_by_test_id("stException").count()
                proof["completed"] = True
            except Exception:
                page.screenshot(path=out / "failed.png")
                (out / "failed.txt").write_text(
                    "\n".join(
                        f.locator("body").inner_text() for f in page.frames if not f.is_detached()
                    )
                )
                raise
            finally:
                try:
                    flow.save_logs()
                finally:
                    ctx.close()
