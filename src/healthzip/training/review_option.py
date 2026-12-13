"""Validate a voluntary plan edit inside the training write transaction."""
from healthzip.ai.muscle_judgment import existing_candidates

from .semantics import TrainingError
from .session_review import review_reading_status, review_state


def resolve_review_option(svc, payload, *, current_session_id, context_id):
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
            raise TrainingError("本次计划已修改，未采纳原选项。请确认回顾已更新后再选择")
        if view.get("change") == "state":
            raise TrainingError("状态记录已变化，未采纳原选项。请先核对不适和疲劳情况")
        raise TrainingError("训练已开始或回顾已更新，请重新核对状态和本次计划")
    if review_reading_status(review) != "permitted":
        raise TrainingError("原安排的资料权限已变化，请重新核对")
    group_index, option_index = payload.get("group_index"), payload.get("option_index")
    if any(type(index) is not int or index < 0 for index in (group_index, option_index)):
        raise TrainingError("可选安排身份无效")
    candidates = existing_candidates(review.get("actions", ()))
    choice = next((candidate for candidate in candidates
                   if candidate["instance_id"] == payload.get("instance_id")
                   and candidate["group_index"] == group_index and candidate["option_index"] == option_index), None)
    if not choice:
        raise TrainingError("该安排没有可写入的授权数值")
    identity = choice["target_set_uuid"]
    # Legacy commands can name the group only by index. Require its UUID
    # whenever more than one target is capable of accepting a numeric option.
    if payload.get("set_id") != identity and (
            "set_id" in payload or len({c["target_set_uuid"] for c in candidates}) != 1):
        raise TrainingError("目标动作或组位已改变，请重新核对本组")
    action = next(a for a in review["actions"] if a["instance_id"] == choice["instance_id"])
    check = action["local_applicability"]
    if check.get("candidate_permitted") is not True or check.get("instance_id") != action["instance_id"]:
        raise TrainingError("不适或疲劳状态待核对，暂不能采用这个安排")
    group = action["groups"][group_index]
    original = group["original_target"]
    row = svc.get_set(identity)
    if (row.get("deleted_at") or row.get("started_at") or row.get("ended_at") or row.get("set_type") != "work"
            or row.get("completion_state") != "draft" or row["session_exercise_id"] != action["instance_id"]
            or row["session_id"] != session["id"] or original["set_uuid"] != identity
            or original["target"] != row["planned"] or original["revision"] != row["revision"]
            or type(payload.get("base_revision")) is not int or payload["base_revision"] != row["revision"]):
        raise TrainingError("本组记录或计划已改变，请重新核对")
    source = group["options"][option_index]["basis"]["source_observation"]
    adoption = {"review_id": review["review_id"], "plan_revision": review["plan_revision"],
                "source_revision": source["revision"], "revision_before": row["revision"],
                "state_versions": review["dependencies"]["authority"]["questionnaire_versions"],
                "candidate_id": choice["id"], "source_set_id": choice["source_set_id"],
                "instance_id": action["instance_id"], "target_set_uuid": identity}
    target = {**row["planned"], "load_value": choice["load"], "load_unit": choice["load_unit"],
              "reps_min": choice["reps"], "reps_max": choice["reps"], "rir": choice.get("rir")}
    return row, target, adoption
