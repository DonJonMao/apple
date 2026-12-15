"""Preserve the unedited candidate run's pass and failure identities, never the local traceback."""

import os, sys, json, shutil, subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET


def candidate_check(candidate, final, output):
    with TemporaryDirectory() as temp:
        test = Path(temp) / "test_training_recheck_425.py"
        shutil.copy2(final / "tests/integration" / test.name, test)
        paths = [candidate / "src", candidate, candidate / "tools", candidate / "tests/training"]
        xml = Path(temp) / "cases.xml"
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", str(test), "--junitxml", str(xml)],
            cwd=candidate,
            env={
                **os.environ,
                "ROOT": str(candidate),
                "PYTHONPATH": os.pathsep.join(map(str, paths)),
            },
            capture_output=True,
            text=True,
        )
        entries = ET.parse(xml).findall(".//testcase")
        failed = [t.attrib["name"] for t in entries if t.find("failure") is not None]
        passed = [t.attrib["name"] for t in entries if not len(t)]
        report = dict(exit_code=result.returncode, failed=failed, passed=passed)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(result.returncode, len(failed), "failed,", len(passed), "passed")
        assert (
            result.returncode == 1 and len(failed) == 13 and len(passed) == 4 and len(entries) == 17
        )


if __name__ == "__main__":
    candidate_check(*[Path(p).resolve() for p in sys.argv[1:]])
