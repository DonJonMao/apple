"""Validated, retry-safe entry of locally measured height and body mass."""

import sys
from datetime import datetime, timezone

_MEASURES = {"height_cm": ("height", "cm"), "body_mass_kg": ("body_mass", "kg")}


def record_measurement(repo, kind, value, observed, *, request_id: str) -> bool:
    """Return True for a new observation, False for the same committed request."""
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError("缺少本次测量的请求身份，请重新打开表单。")
    if not isinstance(kind, str) or kind not in _MEASURES:
        raise ValueError("请核对测量项目。")
    if (type(value) not in (int, float) or not 0 < value <= sys.float_info.max
            or float(value) != value):
        raise ValueError("请填写实际测量的正数。")
    if not isinstance(observed, datetime) or observed.utcoffset() is None:
        raise ValueError("测量时间须包含时区。")
    utc = observed.astimezone(timezone.utc)
    if utc.astimezone(observed.tzinfo) != observed:
        raise ValueError("该时区不存在这个本地时刻，请重新核对。")
    if utc > datetime.now(timezone.utc):
        raise ValueError("测量时间须在当前时刻之前。")
    part, unit = _MEASURES[kind]
    row = {
        "fingerprint": "manual-measurement:" + request_id,
        "measured_at": observed.isoformat(),
        "local_date": observed.date().isoformat(),
        "body_part": part,
        "value": float(value),
        "unit": unit,
        "canonical_type": kind,
        "source": "用户手动测量",
    }
    with repo.transaction(immediate=True):
        previous = repo.one(
            "SELECT * FROM body_measurement WHERE fingerprint=?", (row["fingerprint"],)
        )
        if previous is not None:
            if any(previous[key] != item for key, item in row.items()):
                raise ValueError("这次测量已保存为其他内容，请核对已保存记录。")
            return False
        if not repo.insert_external("body_measurement", row, row.keys()):
            raise ValueError("未能保存测量，请核对后重试。")
        return True
