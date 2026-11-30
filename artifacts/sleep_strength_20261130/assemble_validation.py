"""Check complete disjoint test coverage and final workspace identities."""
import hashlib
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    before = json.loads((OUTPUT / 'full-r4-inputs-before.json').read_text())
    changed = [name for name, digest in before.items() if sha(ROOT / name) != digest]
    assert not changed, changed
    partition = json.loads((OUTPUT / 'final-shards.json').read_text())
    expected = {line for line in (OUTPUT / 'collected-final.txt').read_text().splitlines()
                if line.startswith('tests/') and '::' in line}
    all_files = sum(partition['shards'], [])
    assert len(all_files) == len(set(all_files)) == partition['files']
    modules = {name[:-3].replace('/', '.'): name for name in all_files}
    summaries, seen = [], set()
    for index, assigned in enumerate(partition['shards']):
        document = ET.parse(OUTPUT / f'full-r4-shard-{index}.xml')
        suites = list(document.getroot().iter('testsuite'))
        summary = {'index': index, 'files': len(assigned),
            **{key: sum(int(s.attrib.get(key, 0)) for s in suites)
               for key in ('tests', 'failures', 'errors', 'skipped')},
            'xml_seconds': sum(float(s.attrib.get('time', 0)) for s in suites),
            'log': f'full-r4-shard-{index}.txt', 'junit': f'full-r4-shard-{index}.xml'}
        log = (OUTPUT / summary['log']).read_text()
        summary['warnings'] = int(re.findall(r'\b(\d+) warnings?\b', log)[-1]) if re.search(r'\b\d+ warnings?\b', log) else 0
        assert not any(summary[key] for key in ('failures', 'errors', 'skipped')), summary
        nodes = set()
        for case in document.getroot().iter('testcase'):
            classname = case.attrib['classname']
            module = next((name for name in modules if classname == name or classname.startswith(name + '.')), None)
            assert module is not None, classname
            class_tail = classname[len(module):].lstrip('.')
            node = modules[module] + '::' + ((class_tail.replace('.', '::') + '::') if class_tail else '') + case.attrib['name']
            assert modules[module] in assigned, node
            assert node not in seen and node not in nodes, node
            nodes.add(node)
        assert len(nodes) == summary['tests'], summary
        seen.update(nodes)
        summary['passed'] = len(nodes)
        summaries.append(summary)
    assert seen == expected, {'missing': sorted(expected-seen), 'extra': sorted(seen-expected)}
    initial = json.loads((OUTPUT / 'initial-state.json').read_text())
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip()
    assert head == initial['head'] and branch == initial['branch']
    assert all(sha(ROOT / f['path']) == f['sha256'] for f in initial['untracked_user_files'])
    checks = subprocess.run(['git', 'diff', '--check'], cwd=ROOT, text=True, capture_output=True)
    assert checks.returncode == 0, checks.stdout + checks.stderr
    browser = json.loads((OUTPUT / 'product-browser-r8/results.json').read_text())
    assert all(case['completed'] and not case['errors'] and case['source_before'] == case['source_after'] for case in browser)
    assert all(sha(ROOT / name) == digest for case in browser for name, digest in case['source_after'].items())
    result = {'status': 'passed', 'branch': branch, 'head': head,
        'passed': len(seen), 'failed': 0, 'errors': 0, 'skipped': 0,
        'warnings': sum(s['warnings'] for s in summaries),
        'warning_detail': 'Existing record_property is incompatible with junit_family xunit2; exact warning retained in shard 3.',
        'test_files': len(all_files), 'every_collected_case_once': True,
        'input_files': len(before), 'input_files_unchanged': True,
        'user_pdf_hashes_unchanged': len(initial['untracked_user_files']),
        'browser_checks_passed': sum(len(case['checks']) for case in browser),
        'browser_source_matches_final': True,
        'ruff': 'ruff-final-after-fixture.txt', 'javascript': 'js-final.txt',
        'shards': summaries, 'new_independent_professional_cases': 0,
        'independent_professional_review_and_human_validity': 'pending',
        'deployment_push_merge_or_production_restart': False}
    (OUTPUT / 'full-r4-inputs-after.json').write_text(json.dumps(before, indent=2) + '\n')
    (OUTPUT / 'final-validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
