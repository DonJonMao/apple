"""Shared product viewing defaults, never physiological decision thresholds."""

DEFAULT_WINDOW_DAYS = 30
DEFAULT_BASELINE_DAYS = 28
DEFAULT_TIMEZONE = "Asia/Shanghai"

# Only these viewing/context references may transfer between workflow entry points.
REVIEW_FIELDS = ("window_days", "baseline_days", "window_start", "window_end", "period",
                "cutoff_time", "timezone", "mode", "context_id", "selection_analysis_id", "release_id", "source_run_id")


def baseline_length(context):
    days = context.get("baseline_days", DEFAULT_BASELINE_DAYS)
    if type(days) is not int or days < 1:
        raise ValueError("invalid_baseline_days")
    return days


def explicit_selections(context):
    """Even an empty selection object produces a distinct selection audit."""
    context = context or {}
    return {key: context[key] for key in ("sleep_selection", "reference_selection")
            if isinstance(context.get(key), dict)}
