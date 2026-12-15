"""G. Every primary action is a UI click. Deliberate races use an independent service."""

from pathlib import Path
import sys, json, re
from datetime import datetime, timedelta
from contextlib import closing
from playwright.sync_api import sync_playwright
from browser import app, web, write, Flow, Repository, TrainingService, read_issues
from unittest.mock import patch
from healthzip.training.current import save_equipment_loads


def steps_at(day, repo, iid, loads):
    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(day).astimezone(tz)

    with patch("healthzip.training.current.datetime", TestClock):
        save_equipment_loads(repo, iid, loads, load_unit="kg")


from healthzip.advice import save_profile
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.integration.test_option_scope_422 import PLAN
from tests.muscle_judgment_fixture import BENCH, training_clock
from training_option_browser import select

ROW = "psa.ex.single_arm_dumbbell_row"


def instant(minute):
    return f"2026-12-16T17:{minute:02d}:00+08:00"


def prep(svc, name):
    side = name in {"side", "race"}
    gear = name == "gear"
    exercise = ROW if side else BENCH
    basis = "single_implement_kg" if side else PLAN["load_basis"]
    if name != "none":
        synthetic_authority(
            Path(".local/knowledge"),
            basis,
            actions=["repetition_progression" if gear else "double_progression"],
        )
    save_profile(svc.repo, {"training_goal": "strength"})
    steps = [17.5, 20, 22.5, 25] if side else [50, 55, 60, 65, 70]
    with training_clock("2026-12-01T12:00:00+08:00"):
        station = svc.create_equipment(
            "合成哑铃" if side else "合成杠铃", "dumbbell" if side else "barbell"
        )
    cond = dict(
        equipment_instance_id=station["id"],
        load_basis=basis,
        load_basis_confirmed=True,
        side="left" if side else "both",
        repetition_semantics="per_limb" if side else "simultaneous",
        rom_protocol="full",
        settings={"position": "fixed"},
        settings_confirmed=True,
        reference_protocol=dict(
            protocol_id="synthetic",
            version="1",
            reference_policy_id="first_work_set",
            effort_protocol="self_reported_RIR",
            tempo="controlled",
            rest_protocol="180s",
        ),
    )
    kinds = (
        ["right", "left"] if side else ["baseline"] if gear else ["baseline", "aborted", "warmup"]
    )
    rows = []
    for day, kind in enumerate(kinds):
        start = datetime.fromisoformat(f"2026-12-{11 + 2 * day:02d}T18:00:00+08:00")
        with training_clock(start) as clock:
            session = svc.start_session("过往训练")
            item = svc.add_exercise(
                session["id"], exercise, {**cond, "side": kind} if side else cond
            )
            clock[0] += timedelta(minutes=1)
            fail = kind == "aborted"
            warm = kind == "warmup"
            rows.append(
                svc.add_set(
                    item["id"],
                    dict(
                        set_type="warmup" if warm else "work",
                        completion_state="aborted" if fail else "completed",
                        load_value=20 if warm or side else 60,
                        load_unit="kg",
                        reps=0 if fail else 5 if warm else 10 if gear else 12,
                        rir=2,
                        quality_status="acceptable",
                        stop_reason="pain" if fail else "target_rir",
                        pain_flag=fail,
                        started_at=start.isoformat(),
                        ended_at=clock[0].isoformat(),
                    ),
                )
            )
            clock[0] += timedelta(minutes=1)
            svc.end_session(session["id"])
        steps_at(clock[0].isoformat(), svc.repo, item["id"], steps)
    plan = {**PLAN, "load_basis": basis, "load_value": 20 if side else 55 if gear else 60}
    with training_clock("2026-12-16T16:55:00+08:00"):
        template = svc.create_template(
            "本次安排", [dict(exercise_id=exercise, condition=cond, targets={"sets": [plan]})]
        )
    return dict(kind=name, permission=name != "none", history=rows, plan=plan, template=template)


def permission(c, name="prior", recheck=False, race=False):
    p = c.page
    c.action("pre-state").first.click()
    p.get_by_text("训练前状态（可选）", exact=True).wait_for()
    if not recheck:
        select(p, "疼痛或不适", "有")
        select(p, "不适部位", "肩")
        select(p, "不适侧别", "右侧")
    else:
        p.get_by_text("核对此前报告", exact=False).wait_for()
        assert (
            p.get_by_role("textbox", name="不适对动作的影响").input_value()
            == "右手划船时疼，左侧没问题"
        )
        assert not p.locator('[data-baseweb="tag"]').count()
    f = p.get_by_role("textbox", name="不适对动作的影响", exact=True)
    f.fill("已重新核对，目前不影响这个动作" if recheck else "右手划船时疼，左侧没问题")
    f.press("Tab")
    p.wait_for_timeout(500)
    ctrl = p.get_by_role("combobox", name="已确认不受影响的动作（可选）", exact=True)
    ctrl.click()
    p.get_by_role("option").filter(has_text="第 1 项").first.click()
    p.keyboard.press("Escape")
    p.wait_for_timeout(600)
    c.mark(name + "-form")
    if race:
        change(c, "right", 1)
    c.clock(instant(11 if recheck else 2))
    p.get_by_role("button", name="保存当前状态", exact=True).click()
    if race and AFTER:
        p.get_by_text("动作侧别、器械或设置已变化", exact=False).first.wait_for()
        assert not p.locator('[data-baseweb="tag"]').count()
        p.get_by_text("未采用原动作确认", exact=False).first.wait_for()
        (answer,) = c.service_read(lambda s: s.repo.rows("SELECT * FROM subjective_log"))
        assert (
            answer["pain"] == "reported"
            and answer["side"] == "right"
            and not answer["action_scope_json"]
        )
    else:
        p.get_by_text("已保存。", exact=True).wait_for()
    c.mark(name + "-sent")
    c.clock(instant(12 if recheck else 3))
    c.back()
    c.refresh()
    c.mark(name + "-ready")


def change(c, side, minute):
    with closing(Repository(c.database)) as repo, training_clock(instant(minute)):
        svc = TrainingService(repo)
        old = svc.get_session_exercise(c.iid)
        svc.update_condition(
            c.iid, {**old["condition"], "side": side}, base_revision=old["revision"]
        )


def gear(c, steps, minute, side=False):
    p = c.page
    c.click("instance-more", c.iid)
    c.action("instance-settings").click()
    box = p.get_by_role("textbox", name="实际可用档位（逗号分隔）")
    box.wait_for()
    if side:
        c.clock(instant(minute - 1))
        p.locator("summary").filter(has_text="维护本次动作条件").click()
        select(p, "侧别", "右侧" if AFTER else "right")
        c.mark("side-edited")
        p.get_by_role("button", name="保存本次条件（执行后须新建条件）", exact=True).click()
        c.wait(lambda: c.current_row()["condition"]["side"] == "right")
        web.settled(p)
        p.wait_for_timeout(450)
    c.clock(instant(minute))
    box.fill(",".join(map(str, steps)))
    select(p, "档位单位", "kg")
    c.mark("gear-" + str(minute))
    p.get_by_role("button", name="保存本动作档位").click()
    p.get_by_text("档位已保存。").wait_for()
    c.clock(instant(minute + 1))
    c.back()


def show(c, label):
    c.click("advice", c.iid)
    c.top()
    reading = c.mark(label)
    available = (
        c.action("check-option-plan", c.uid).count()
        + c.action("apply-review-option", c.uid).count()
    )
    assert available in {0, 1}
    c.proof["steps"][label]["available"] = available
    return available, reading


def apply(c, label, ok=True, recheck=True):
    p = c.page
    uid = c.uid
    if recheck and c.action("check-option-plan", uid).count():
        before = c.current_row()
        c.click("check-option-plan", uid)
        c.wait(lambda: c.action("apply-review-option", uid).count() == 1, "second confirmation")
        c.mark(label + "-checked")
        assert c.current_row() == before
    btn = c.action("apply-review-option", uid)
    btn.scroll_into_view_if_needed()
    c.mark(label + "-button")
    c.click("apply-review-option", uid)
    reading = c.mark(label + "-receipt")
    r = c.proof["steps"][label + "-receipt"]
    r["row"] = c.current_row()
    assert r["receipt"]["status"] == ("saved" if ok else "error"), r["receipt"]
    if not ok:
        assert r["row"]["planned"] == c.session["sets"][0]["planned"]
    return reading


def run(browser, case, width, out):
    with app(browser, out / case, width, lambda svc: prep(svc, case), instant(0)) as c:
        c.open()
        p = c.page
        target = c.session["sets"][0]
        c.uid = target["set_uuid"]
        c.iid = target["session_exercise_id"]
        uid = c.uid
        if case == "side":
            permission(c)
            other = c.other_page()
            old = Flow(other, c.database, c.output)
            old.base = c.base
            old.at = instant(3)
            old.proof = c.proof
            old.uid = uid
            old.iid = c.iid
            old.session = c.session
            other.goto(c.base)
            other.get_by_role("button", name="继续本次训练").first.click()
            other.wait_for_timeout(2700)
            old.mark("other")
            old.wait(
                lambda: (
                    old.testid("strength-home").is_visible()
                    or old.testid("training-workbench").is_visible()
                )
            )
            if old.testid("strength-home").is_visible():
                old.click("open-session")
            old.status("ready")
            assert show(old, "before-change")[0] == 1
            p.bring_to_front()
            gear(c, [17.5, 20, 22.5, 25], 6, side=True)
            other.bring_to_front()
            old.at = c.at
            apply(old, "stale", False)
            other.context.close()
            p.bring_to_front()
            c.refresh()
            c.mark("changed")
            available, reading = show(c, "changed-option")
            assert available == int(not AFTER)
            if AFTER:
                assert "暂停进阶" in reading and "待核对" in reading
                c.click("history-back")
                permission(c, "recheck", True)
                assert show(c, "renewed")[0] == 1
            c.clock(instant(14))
            apply(c, "accepted")
        elif case == "gear":
            c.fill_row(uid, load="55", quantity="8", rir="2")
            gear(c, [40, 45, 50, 55], 3)
            c.refresh()
            c.mark("changed")
            available, reading = show(c, "changed-option")
            assert available == int(not AFTER)
            if AFTER:
                assert "没有 60 kg" in reading
                c.click("history-back")
                gear(c, [40, 45, 50, 55, 60], 6)
                c.refresh()
                assert show(c, "renewed")[0] == 1
                c.click("check-option-plan", uid)
                c.wait(lambda: c.action("apply-review-option", uid).is_visible())
                c.mark("renewed-checked")
                with closing(Repository(c.database)) as other:
                    steps_at(instant(8), other, c.iid, [55, 65])
                c.clock(instant(9))
                apply(c, "after-other", False, recheck=False)
                c.click("history-back")
                c.refresh()
                assert show(c, "gap")[0] == 0
                c.click("history-back")
                gear(c, [55, 60, 65], 11)
                c.refresh()
                assert show(c, "final")[0] == 1
            c.clock(instant(14))
            apply(c, "accepted")
            fields = c.row(uid)
            vals = {
                k: fields.locator('[data-field="' + k + '"]').input_value()
                for k in ("load_value", "reps", "rir")
            }
            c.proof["local_after"] = vals
            assert list(vals.values()) == ["55", "8", "2"]
        elif case == "race":
            permission(c, "race", race=True)
            assert show(c, "changed-option")[0] == 0
        else:
            available, reading = show(c, "changed-option")
            assert available == int(not AFTER and case == "warm")
            if available:
                apply(c, "accepted")
            if AFTER:
                assert "中止" in reading and "最近可比完成" in reading
                c.testid("restricted-originals").locator("summary").click()
                orig = c.testid("restricted-originals").inner_text()
                assert (
                    "12/11" in orig
                    and "12/13" in orig
                    and "60 kg × 0 次" in orig
                    and "60 kg × 12 次" in orig
                ), orig
                c.mark("originals")
                c.click("history-back")
                c.fill_row(uid, load="40", quantity="5", rir="1")
                c.mark("manual")
        after = c.proof["final_row"] = c.current_row()
        plan = after["planned"]
        assert (
            after["completion_state"] == "draft"
            and after["load_value"] is after["reps"] is after["rir"] is None
        )
        assert (
            plan["load_value"]
            == {"side": 22.5, "race": 20, "warm": 60 if AFTER else 65, "none": 60, "gear": 60}[case]
        )
        if case in {"gear", "side"}:
            assert plan["reps_min"] == plan["reps_max"] == (12 if case == "gear" else 8)
        counts = c.service_read(
            lambda s: [
                dict(r)
                for r in s.repo.rows(
                    "SELECT event_id,action,status FROM training_event WHERE action LIKE '%review_option' OR action='update_set_target'"
                )
            ]
        )
        c.proof["events"] = counts
        assert len(
            [
                x
                for x in counts
                if x["action"] == "apply_session_review_option" and x["status"] == "applied"
            ]
        ) == int(plan != target["planned"])
        print("PASS", case, width, flush=True)


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    AFTER = sys.argv[2] == "after"
    width = int(sys.argv[3])
    with sync_playwright() as pw:
        b = web.browser_launch(pw)
        for case in sys.argv[4:]:
            run(b, case, width, out)
        b.close()
