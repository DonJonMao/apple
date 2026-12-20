"""Closed set of compatible calendar readers. Never promote an unknown document."""

REPORT_VERSION = "joint-period-report-4.32.0"
DAY_REPORT_VERSION = REPORT_VERSION
GRAPH_VERSION = "working-set-graph-10"
OBSERVATION_VERSION = "observation-reading-17"
READING_VERSION = "report-reading-view-19"
MULTI_VERSION = "calendar-multi-period-1.15"
DIRECTORY_VERSION = 3
PREVIOUS_PUBLICATION_VERSION = "validated-calendar-content-1"
PUBLICATION_VERSION = "validated-calendar-content-2"

# Older inline documents can have no calendar version. Once a document
# identifies as a calendar report it must match a released contract.
_CALENDAR_VERSIONS = {
    "joint-period-report-" + release for release in (
        "1.3.1", "2.0.0", "3.0.0", "3.0.1", "3.0.2", "4.0.0", "4.1.1",
        *(f"4.{minor}.0" for minor in range(2, 30)), "4.14.1", "4.25.1", "4.29.1", "4.29.2", "4.30.0", "4.30.1", "4.31.0", "4.31.1"
    )
} | {REPORT_VERSION}
_GRAPHS = {f"working-set-graph-{n}": n for n in range(1, 11)}
_OBSERVATIONS = {f"observation-reading-{n}": n for n in range(1, 18)}
_VIEW_BY_OBSERVATION = {
    n: f"report-reading-view-{max(12, n + 2)}" for n in _OBSERVATIONS.values()
}


def check_calendar_version(version):
    if version is None:
        return
    if not isinstance(version, str) or (
        version.startswith("joint-period-report-") and version not in _CALENDAR_VERSIONS
    ):
        raise ValueError("unsupported_report_version")


def graph_generation(version):
    if not isinstance(version, str) or version not in _GRAPHS:
        raise ValueError("unsupported_report_graph_version")
    return _GRAPHS[version]


def graph_capabilities(generation):
    """HTML and JS both use the same projection of a supported graph."""
    return {
        "legacy": generation == 1,
        "current": generation >= 3,
        "annotated": generation >= 4,
        "indexed": generation >= 5,
        "scoped": generation >= 6,
        "status": generation >= 8,
        "concise": generation >= 9,
        "document": generation >= 10,
    }


def observation_generation(version):
    if not isinstance(version, str) or version not in _OBSERVATIONS:
        raise ValueError("unsupported_report_observation_version")
    return _OBSERVATIONS[version]


def reading_version(summary):
    if not summary:
        return "report-reading-view-4"
    return _VIEW_BY_OBSERVATION[observation_generation(summary.get("version"))]
