"""Read five supplied 4.19 reviews from the ZIP without extracting or running any of its code."""
import gzip
import json
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
FILES = {"fresh/short_one_min": "3-449", "fresh/normal_min": "3-450", "fresh/short_many_min": "3-225",
         "extras/one_minute": "4-449", "extras/unchanged_sleep": "4-450"}


def check(package):
    result = {}
    with ZipFile(package) as archive:
        for path, key in FILES.items():
            filename = "HZ419/" + path + ".json.gz"
            data = archive.read(filename)
            replay = json.loads(gzip.decompress(data))
            original = replay["review"]
            assert original["review_id"] == replay["review_id"]
            current = json.loads(gzip.decompress((ROOT / "before" / (key + ".json.gz")).read_bytes()))
            assert current["body"]["review_baselines"]["main_sleep"] == original["body"]["review_baselines"]["main_sleep"]
            assert current["session_plan_snapshot"]["items"] == original["session_plan_snapshot"]["items"]
            for field in ("cutoff_time", "timezone"):
                assert current[field] == original[field]
            for reading in (current["today_reading"], original["today_reading"]):
                del reading["instance_id"]
            assert current["today_reading"] == original["today_reading"]
            result[filename] = {"sha256": sha256(data).hexdigest(), "source_review_id": replay["review_id"],
                "local_case": key, "local_review_id": current["review_id"], "matched_baseline": True,
                "matched_plan_items": True, "matched_reading_except_instance_id": True}
    return result


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for offline verification.")
    print(json.dumps(check(sys.argv[1]), ensure_ascii=False, indent=2))
