"""Exact licensed publisher text in an isolated, simulated-date test library."""
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from healthzip.knowledge import KnowledgeWorkbench
from healthzip.knowledge.muscle_judgment import set_muscle_judgment_permission
from healthzip.knowledge.muscle_judgment_corpus import (
    PUBLIC_MUSCLE_METHODS,
    register_public_muscle_method,
)

FIXTURE_AT = "2026-10-01T00:00:00+00:00"


def seed_public_judgment_knowledge(root, *, endpoint, sources=None, display=True, export=True):
    """Never grant purposes in an existing library or to an external endpoint."""
    folder = Path(sources or "/dev/shm/healthzip-muscle-judgment-run/public-sources")
    root = Path(root)
    if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost", "::1"} or root.exists():
        raise ValueError("A new isolated knowledge root and a loopback endpoint are required")
    receipts = []
    with ExitStack() as stack:
        for module in ("store", "core", "muscle_judgment", "muscle_judgment_corpus"):
            stack.enter_context(patch(f"healthzip.knowledge.{module}.now", return_value=FIXTURE_AT))
        library = stack.enter_context(closing(KnowledgeWorkbench(root)))
        for pub in PUBLIC_MUSCLE_METHODS:
            entry = register_public_muscle_method(library, pub["id"], (folder / pub["filename"]).read_bytes(),
                                                 operator="isolated evaluation operator")
            for span_id in entry["span_sha256"]:
                set_muscle_judgment_permission(library, span_id, endpoint=endpoint, reviewer="isolated evaluation operator",
                    rationale="Publisher CC BY 4.0 exact text. Fixture permission restricted to the controlled loopback endpoint.",
                    display=display, export=export, commercial=True)
            receipts.append(entry)
    return receipts
