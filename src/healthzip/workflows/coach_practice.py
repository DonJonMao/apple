"""Choose a practical follow-up from complete, already frozen body/set pairs."""

from healthzip.science.contracts import instant

from .coach_body import _match_tracks

_PHYSIOLOGY = ("resting_heart_rate_bpm", "hrv_sdnn_ms", "hrv_rmssd_ms")


def _sleep_reference(multi, pair):
    deviations = multi.get("body_deviations") or {}
    revision_index = multi.get("body_source_revisions") or {}
    source_revisions = {row["record_ref"]: row for row in pair["source_revisions"] if isinstance(row, dict)}
    expected = {(ref, revision_index.get(ref)) for ref in pair["source_record_refs"]}
    if any(revision is None or ref not in source_revisions for ref, revision in expected):
        return None
    for evaluation in (deviations.get("metrics", {}).get("sleep_stage") or {}).get("evaluations", ()):
        day = deviations.get("daily_facts", {}).get(evaluation["daily_fact_id"], {})
        refs = {(row["record_ref"], row["revision"]) for row in day.get("records", ())}
        if (refs != expected or day.get("episode_id") != pair["exposure_id"]
                or day.get("value") != pair["value"] or evaluation.get("value") != pair["value"]
                or day.get("unit") != pair["unit"] or evaluation.get("unit") != pair["unit"]
                or not evaluation.get("reference_interval")):
            continue
        limit = instant(pair["training_started_at"])
        if all(instant(row["observed_at"]) < limit and instant(row["available_at"]) <= limit
               and instant(row["available_at"]) == instant(source_revisions[row["record_ref"]]["available_at"])
               for row in day["records"]):
            return {"daily_fact_id": evaluation["daily_fact_id"], "value": evaluation["value"],
                    "reference_interval": evaluation["reference_interval"],
                    "reference_center": evaluation["reference_center"]}
    return None


def body_practice_context(focus, tracks, facts, multi):
    """Reuse original identities and pretraining timing; never infer a cause."""
    if not focus:
        return None
    selected = [tracks[action["track_id"]] for action in focus["actions"]]
    declining = [track for track in selected if track["values"][-1] < track["values"][0]]
    if not declining:
        return None
    readings = {}
    for track, originals, fact, matched in _match_tracks(declining, facts):
        metric = fact["metric"]
        if metric in readings:
            continue
        pairs = sorted(matched.values(), key=lambda pair: (pair["date"], pair["body_observed_at"]))
        if (len(pairs) < 2 or len(pairs) != len(originals)
                or any(pair["timing"] != "before_training" for pair in pairs)):
            continue
        if metric == "sleep_stage":
            ranges = [_sleep_reference(multi, pair) for pair in pairs]
        elif metric in _PHYSIOLOGY:
            ranges = [(fact.get("personal_ranges") or {}).get(pair["pair_id"]) for pair in pairs]
        elif metric == "subjective_fatigue":
            ranges = []
        else:
            continue
        if metric != "subjective_fatigue" and not all(ranges):
            continue
        readings[metric] = {"fact_id": fact["fact_id"], "series_id": track["series_id"],
                            "pairs": pairs, "ranges": ranges}
    if not readings:
        return None
    latest = {metric: row["pairs"][-1] for metric, row in readings.items()}
    unusual = []
    for metric in _PHYSIOLOGY:
        if metric not in readings:
            continue
        reading = readings[metric]["ranges"][-1]
        lower, upper = reading["reference_interval"]
        value = reading["daily_value"]
        if (metric == "resting_heart_rate_bpm" and value > upper) or (metric != "resting_heart_rate_bpm" and value < lower):
            unusual.append(metric)
    fatigue = latest.get("subjective_fatigue")
    # This is the questionnaire's explicit '明显/很强' anchor, not a new score.
    feels_tired = fatigue is not None and fatigue["value"] >= 3
    sleep = readings.get("sleep_stage")
    short_sleep = bool(sleep and sleep["ranges"][-1]["value"] < sleep["ranges"][-1]["reference_interval"][0])
    shared_session = bool(fatigue and any(latest[metric]["session_id"] == fatigue["session_id"] for metric in unusual))
    if unusual and feels_tired and shared_session:
        kind = "body_and_fatigue"
        line = "下次先按练前疲劳感调整安排。仍明显疲劳时，可以把训练练轻一些或安排休息，再看身体读数是否回到个人范围、完成次数是否回升。"
    elif short_sleep:
        kind = "short_sleep"
        line = "先给睡眠留出回到自己平时时长的时间。睡眠回到个人通常范围后，再对照同条件下的完成次数是否回升。"
    elif unusual:
        kind = "body_departure"
        line = "下次开练前先核对静息心率或 HRV 是否仍偏离个人范围，结合当天疲劳感调整训练安排，再看同条件完成次数是否回升。"
    elif feels_tired:
        kind = "reported_fatigue"
        line = "下次先看练前疲劳感。仍明显疲劳时，可以把训练练轻一些或安排休息，等体感好转再对照完成次数。"
    elif all(metric in readings for metric in (*_PHYSIOLOGY, "sleep_stage")) and all(
            all(reading["reference_interval"][0] <= reading.get("daily_value", reading.get("value"))
                <= reading["reference_interval"][1] for reading in readings[metric]["ranges"])
            for metric in (*_PHYSIOLOGY, "sleep_stage")):
        kind = "measured_body_usual"
        line = "已测的睡眠、静息心率和 HRV 都在个人通常范围内，先按当天体感调节训练。下一场固定已有的可比条件，看完成次数能否回升。"
    else:
        return None
    if kind == "body_and_fatigue" and short_sleep:
        line += "这段时间睡眠也偏短，先给自己留足平时的睡眠时间。"
    return {"kind": kind, "statement": line, "metrics": list(readings),
            "fact_ids": [row["fact_id"] for row in readings.values()],
            "pair_ids": list(dict.fromkeys(pair["pair_id"] for row in readings.values() for pair in row["pairs"])),
            "daily_fact_ids": list(dict.fromkeys(reading["daily_fact_id"] for row in readings.values()
                                                for reading in row["ranges"]))}
