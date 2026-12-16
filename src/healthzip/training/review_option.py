"""Validate a voluntary plan edit inside the training write transaction."""
import json

from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.science.contracts import instant

from .current import _equipment_as_of
from .daily_history import _review_comparability
from .option_scope import equipment_refusal, option_plan, same_plan, work_positions
from .semantics import TrainingError, timestamp
from .session_review import review_reading_status, review_state


def resolve_review_option(svc, payload, *, current_session_id, context_id, checking=False):
    """All identifiers must belong to one current, applicable, unstarted group."""
    session = svc._session(current_session_id)
    if (session["id"] != svc._session(payload["session_id"])["id"]
            or session.get("deleted_at") or session["session_status"] not in {"draft", "in_progress", "paused"}):
        raise TrainingError("本场已结束或训练已切换，请重新核对")
    view = review_state(svc.repo, session["id"], context_id=context_id, user_id=svc.user_id)
    review = view.get("review") or {}
    if (view.get("status") != "ready" or review.get("review_id") != payload.get("review_id")
            or review.get("context_id") != context_id or review["session_uuid"] != session["session_uuid"]
            or view["plan_revision"] != payload.get("plan_revision")):
        if view.get("change") == "plan":
            raise TrainingError("本次计划已修改，未采纳原选项。请核对动作侧别、器械和本组计划，确认回顾已更新后再选择")
        if view.get("change") == "equipment":
            raise TrainingError("器械档位已变化，未采纳原选项。请核对可用重量和单位")
        if view.get("change") == "state":
            raise TrainingError("状态记录已变化，未采纳原选项。请先核对不适和疲劳情况")
        raise TrainingError("训练已开始或回顾已更新，请重新核对状态和本次计划")
    if review_reading_status(review) != "permitted":
        raise TrainingError("原安排的资料权限已变化，请重新核对")
    group_index, option_index = payload.get("group_index"), payload.get("option_index")
    if any(type(index) is not int or index < 0 for index in (group_index, option_index)):
        raise TrainingError("可选安排身份无效")
    action = next((item for item in review["actions"] if item["instance_id"] == payload.get("instance_id")), None)
    if (not action or group_index >= len(action["groups"])
            or option_index >= len(action["groups"][group_index]["options"])):
        raise TrainingError("可选安排身份无效")
    group = action["groups"][group_index]
    option = group["options"][option_index]
    access = option.get("confirmation") or {}
    check = action["local_applicability"]
    if check.get("candidate_permitted") is not True or check.get("instance_id") != action["instance_id"]:
        reason = next(iter(check.get("limitations", []) + check.get("pending", [])), "")
        # The receipt can appear away from its card. Cross-instance reasons
        # already name the source, while a local restriction needs its label.
        own = next((row for row in action["history"].get("restriction_records", ())
                    if row.get("session_exercise_id") == action["instance_id"]), None)
        if own:
            side = {"left": "左侧", "right": "右侧"}.get(own.get("side"))
            if side and own.get("source_position") is not None:
                reason = f"第 {own['source_position'] + 1} 项{side} · {reason}"
        raise TrainingError((reason + "。" if reason else "") + "请先核对今日状态，暂不能采用这个安排")
    if access.get("status") == "equipment_unavailable":
        raise TrainingError(access["reason"] + "，保留本组计划")
    if access.get("status") == "other_group":
        raise TrainingError("依据来自其他工作组，不能改写本组计划")
    if access.get("status") == "already_planned":
        raise TrainingError("这项安排已在计划中，无需重复采纳")
    candidates = existing_candidates(review.get("actions", ()), include_plan_checks=True)
    choice = next((candidate for candidate in candidates
                   if candidate["instance_id"] == payload.get("instance_id")
                   and candidate["group_index"] == group_index and candidate["option_index"] == option_index), None)
    if not choice:
        raise TrainingError("该安排没有可写入的授权数值")
    if "candidate_id" in payload and payload["candidate_id"] != choice["id"]:
        raise TrainingError("进阶方案已变化，请重新核对")
    identity = choice["target_set_uuid"]
    # Legacy commands can name the group only by index. Require its UUID
    # whenever more than one target is capable of accepting a numeric option.
    if payload.get("set_id") != identity and (
            "set_id" in payload or len({c["target_set_uuid"] for c in candidates}) != 1):
        raise TrainingError("目标动作或组位已改变，请重新核对本组")
    requires_check = access["status"] == "check_plan"
    if checking and not requires_check:
        raise TrainingError("这个安排无需额外核对")
    if requires_check and payload.get("checked_plan_candidate_id") != choice["id"]:
        raise TrainingError("请先核对原计划与调整后的目标")
    original = group["original_target"]
    row = svc.get_set(identity)
    if (row.get("deleted_at") or row.get("started_at") or row.get("ended_at") or row.get("set_type") != "work"
            or row.get("completion_state") != "draft" or row["session_exercise_id"] != action["instance_id"]
            or row["session_id"] != session["id"] or original["set_uuid"] != identity
            or original["target"] != row["planned"] or original["revision"] != row["revision"]
            or type(payload.get("base_revision")) is not int or payload["base_revision"] != row["revision"]):
        raise TrainingError("本组记录或计划已改变，请重新核对")
    source = option["basis"]["source_observation"]
    original_row = svc.get_set(choice["source_set_id"])
    source_instance = svc.get_session_exercise(original_row["session_exercise_id"])
    target_instance = svc.get_session_exercise(action["instance_id"])
    position = work_positions(source_instance["sets"]).get(source["set_uuid"])
    if (not position or position != work_positions(target_instance["sets"]).get(identity)
            or position != access["source_position"] or position != access["target_position"]
            or original_row.get("deleted_at") or original_row["completion_state"] != "completed"
            or source["session_exercise_id"] != source_instance["id"]
            or source_instance.get("deleted_at") or target_instance.get("deleted_at")
            or svc._session(original_row["session_id"]).get("deleted_at")
            or original_row["session_id"] == row["session_id"]
            or any(original_row.get(key) != source.get(key) for key in (
                "set_uuid", "session_id", "revision", "completion_state", "set_type", "ended_at"))
            or not _review_comparability(original_row, target_instance["condition"])["comparable"]):
        raise TrainingError("原组记录或适用条件已变化，请重新核对")
    settings = _equipment_as_of(svc.repo, target_instance, instant(timestamp()), svc.user_id)
    if reason := equipment_refusal(settings, target_instance["condition"], row["planned"], choice):
        raise TrainingError(reason + "，保留本组计划")
    if settings != action["settings"]:
        raise TrainingError("本场器械档位已变化，请重新核对可用重量和单位")
    target = option_plan(row["planned"], choice, target_instance["condition"])
    if access.get("proposed") != target:
        raise TrainingError("目标条件已变化，请重新核对")
    if same_plan(row["planned"], target):
        raise TrainingError("这项安排已在计划中，无需重复采纳")
    adoption = {"review_id": review["review_id"], "plan_revision": review["plan_revision"],
                "source_revision": source["revision"], "revision_before": row["revision"],
                "state_versions": review["dependencies"]["authority"]["questionnaire_versions"],
                "candidate_id": choice["id"], "source_set_id": choice["source_set_id"],
                "instance_id": action["instance_id"], "target_set_uuid": identity}
    adoption.update(source_work_position=position, target_work_position=position,
                    strategy=option["strategy"], plan_before=row["planned"], plan_after=target,
                    check_reasons=access["checks"], plan_checked=requires_check)
    if requires_check and not checking:
        event_id = payload.get("check_event_id")
        recorded = isinstance(event_id, str) and svc.conn.execute(
            "SELECT result_json FROM training_event WHERE event_id=? AND user_id=? AND status='applied' "
            "AND action='check_session_review_option' AND entity_type='session_review_check' AND entity_id=?",
            (event_id, svc.user_id, review["review_id"])).fetchone()
        if not recorded or json.loads(recorded[0]).get("checked_option") != adoption:
            raise TrainingError("请先核对这组的原计划和采用后的目标，再单独确认写入")
        adoption["check_event_id"] = event_id
    return row, target, adoption
