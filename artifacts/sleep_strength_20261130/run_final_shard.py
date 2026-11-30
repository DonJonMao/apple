"""Run one disjoint file shard on the final unchanged implementation."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent


def main(index):
    partition = json.loads((OUTPUT / "final-shards.json").read_text())
    files = partition["shards"][index]
    temporary = Path('/home/sn_maozhifang/healthzip-goal-validation-20261130/tmp')
    command = [str(ROOT / '.venv/bin/python'), '-m', 'pytest', '-q', *files,
        '--basetemp=' + str(temporary / f'full-r4-shard-{index}'),
        '-o', 'cache_dir=' + str(temporary / f'cache-full-r4-shard-{index}'),
        '--junitxml=' + str(OUTPUT / f'full-r4-shard-{index}.xml')]
    (OUTPUT / f'full-r4-shard-{index}-command.json').write_text(json.dumps(command, indent=2) + '\n')
    environment = dict(os.environ, TMPDIR=str(temporary))
    with (OUTPUT / f'full-r4-shard-{index}.txt').open('w') as log:
        completed = subprocess.run(command, cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
    print(json.dumps({'shard': index, 'exit_code': completed.returncode, 'test_files': len(files)}))
    return completed.returncode


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', type=int, choices=range(4), required=True)
    sys.exit(main(parser.parse_args().index))
