"""Run against the unmodified release. Preserve the exact rejected add_set and its local row."""
import json
import runpy
import sys
from pathlib import Path

original = Path(sys.argv[1]).resolve()
work = Path(sys.argv[2]).resolve()
work.mkdir(exist_ok=True, parents=True)
driver = work / 'record.py'
driver.write_text(original.read_text().replace(
    'for branch in ("copy", "normal", "notes", "conflict"):','for branch in ("copy",):'
).replace('capture("10_copy_after_end")', '''capture("10_copy_after_end")
                    old = p.evaluate("({event:state.outbox[0],row:current().exercises[0].sets[1]})")
                    (out / "legacy.json").write_text(json.dumps(old,ensure_ascii=False,indent=2))
'''))
runpy.run_path(str(driver), run_name='__main__')
