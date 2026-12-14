"""Use the same simulated Shanghai Sunday for the host app and its SQLite clock."""

import os
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from strength_workbench_browser_check import isolated_app as start

SUNDAY = datetime.fromisoformat("2026-12-13T16:56:00+08:00")


@contextmanager
def isolated_app(root, folder):
    clock = folder.resolve() / "clock.so"
    subprocess.run(
        ["gcc", "-fPIC", "-shared", "-o", str(clock), str(Path(__file__).with_name("calendar.c"))],
        check=True,
    )
    variables = dict(
        LD_PRELOAD=str(clock), SYNTHETIC_SHIFT_SECONDS=str(int(SUNDAY.timestamp() - time.time()))
    )
    with patch.dict(os.environ, variables), start(root, folder) as base:
        # Only the subprocess uses the simulated clock. Playwright sets JS dates separately.
        os.environ.pop("LD_PRELOAD", None)
        yield base
