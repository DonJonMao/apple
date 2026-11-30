"""Run every discovered test file exactly once in four immutable source copies."""
import collections
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

ROOT = pathlib.Path('/home/sn_maozhifang/apple')
CACHE = pathlib.Path('/home/sn_maozhifang/.cache/healthzip-product-repair-20261130')
SOURCE = CACHE / 'final-095e23e'
OUT = ROOT / 'artifacts/product_repair_20261130/validation/full-reading4'
manifest = json.loads((OUT.parent / 'reading4/source-manifest.json').read_text())
resources = json.loads((OUT.parent / 'reading4/test-input-manifest.json').read_text())
lines = (OUT / 'discovery.txt').read_text().splitlines()
nodeids = [line for line in lines if line.startswith('tests/') and '::' in line]
assert len(nodeids) == len(set(nodeids)) and nodeids
discovery_summary = [line for line in lines if " tests collected in " in line]
assert len(discovery_summary) == 1
assert int(discovery_summary[0].split()[0]) == len(nodeids)
by_file = collections.Counter(node.split('::', 1)[0] for node in nodeids)
weights = collections.defaultdict(float)
for path in (ROOT / 'artifacts/product_20261130/validation/full-final-r5').glob('shard-*.xml'):
    for case in ET.parse(path).iter('testcase'):
        classname = case.get('classname', '')
        for filename in by_file:
            module = filename[:-3].replace('/', '.')
            if classname == module or classname.startswith(module + '.'):
                weights[filename] += float(case.get('time', 0))
                break
buckets = [[] for _ in range(4)]
loads = [0.0] * 4
for filename in sorted(by_file, key=lambda name: weights.get(name, max(1, by_file[name] * .35)), reverse=True):
    index = min(range(4), key=lambda i: loads[i])
    buckets[index].append(filename)
    loads[index] += weights.get(filename, max(1, by_file[filename] * .35))
assert sorted(f for bucket in buckets for f in bucket) == sorted(by_file)
(OUT / 'assignments.json').write_text(json.dumps(buckets, indent=2) + '\n')
results = {'status': 'running', 'tested_commit': '095e23ef54f9457190ec5ca9310b556171b7ba88', 'runtime_code_commit': '095e23ef54f9457190ec5ca9310b556171b7ba88',
    'data': 'isolated synthetic tests; tracked public resources; no .local copied',
    'source_files': len(manifest), 'static_test_input_files': len(resources),
    'tests_discovered': len(nodeids), 'test_files': len(by_file),
    'method': 'each discovered file exactly once; four independent immutable source copies; historical times only for balancing',
    'controller_sha256': hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(), 'shards': []}

def write():
    (OUT / 'results.json').write_text(json.dumps(results, indent=2) + '\n')

pending = []
for index, files in enumerate(buckets):
    directory = CACHE / f'pytest-reading4-shard-{index}'
    assert not directory.exists(), 'never overwrite a previous run'
    shutil.copytree(SOURCE, directory, ignore=shutil.ignore_patterns('.venv', '__pycache__', '.pytest_cache', '.local'))
    (directory / '.venv').symlink_to(ROOT / '.venv', target_is_directory=True)
    assert all(hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest for name, digest in {**manifest, **resources}.items())
    temporary = CACHE / f'pytest-reading4-temp-{index}'
    temporary.mkdir()
    log = (OUT / f'shard-{index}.log').open('w')
    command = [str(ROOT / '.venv/bin/python'), '-m', 'pytest', '-q', *files,
        '--basetemp', str(temporary / 'cases'), '--junitxml', str(OUT / f'shard-{index}.xml')]
    start = time.perf_counter()
    process = subprocess.Popen(command, cwd=directory, stdout=log, stderr=subprocess.STDOUT,
        env={**os.environ, 'PYTHONPATH': str(directory / 'src') + ':' + str(directory),
            'TMPDIR': str(temporary), 'SQLITE_TMPDIR': str(temporary)})
    item = {'shard': index, 'pid': process.pid, 'test_files': len(files), 'estimated_balance_s': loads[index],
        'source_directory': str(directory), 'exit_code': None}
    results['shards'].append(item)
    pending.append((process, log, start, directory, item))
write()
while pending:
    for entry in list(pending):
        process, log, start, directory, item = entry
        if process.poll() is None:
            continue
        item.update(exit_code=process.returncode, seconds=time.perf_counter() - start)
        log.close()
        item['source_changes'] = [name for name, digest in {**manifest, **resources}.items()
            if hashlib.sha256((directory / name).read_bytes()).hexdigest() != digest]
        pending.remove(entry)
        write()
        print(json.dumps(item), flush=True)
    if pending:
        time.sleep(.5)
counts = collections.Counter(passed=0, failure=0, error=0, skipped=0)
for index in range(4):
    path = OUT / f'shard-{index}.xml'
    if not path.exists():
        counts['error'] += 1
        continue
    for case in ET.parse(path).iter('testcase'):
        status = next((tag for tag in ('failure', 'error', 'skipped') if case.find(tag) is not None), 'passed')
        counts[status] += 1
results.update(counts=dict(counts), tests_executed=sum(counts.values()),
    source_changes_in_authoritative_worktree=[name for name, digest in {**manifest, **resources}.items()
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest])
results['discovery_count_matches'] = results['tests_discovered'] == results['tests_executed']
results['status'] = 'passed' if (all(item['exit_code'] == 0 and not item['source_changes'] for item in results['shards'])
    and not results['source_changes_in_authoritative_worktree'] and results['discovery_count_matches']
    and counts['passed'] == len(nodeids) and counts['failure'] == counts['error'] == counts['skipped'] == 0) else 'failed'
write()
print(json.dumps(results), flush=True)
raise SystemExit(0 if results['status'] == 'passed' else 1)
