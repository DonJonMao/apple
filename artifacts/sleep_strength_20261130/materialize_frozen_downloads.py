"""Write exact frozen download bytes alongside newline-formatted reading files."""
import hashlib
import json
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report

FOLDER = Path(__file__).resolve().parent / 'reports-final'


def main():
    receipt = json.loads((FOLDER / 'receipt.json').read_text())
    assert receipt['synthetic_only'] is True
    rows = []
    for item in receipt['reports']:
        database = Path(receipt['workspace']) / (item['scenario'] + '.sqlite3')
        with closing(Repository(database)) as repo:
            report = load_report(repo, item['report_id'])
        content = report['markdown'].encode()
        digest = hashlib.sha256(content).hexdigest()
        assert digest == item['download_sha256']
        name = item['scenario'] + '-' + item['period']
        target = FOLDER / (name + '.download.md')
        with target.open('xb') as stream:
            stream.write(content)
        rows.append({'report_id': item['report_id'], 'download_file': target.name,
            'sha256': digest, 'matches_frozen_body_and_report_receipt': True,
            'reading_file': name + '.md',
            'reading_file_adds_terminal_newline': (FOLDER / (name + '.md')).read_bytes() == content + b'\n'})
    (FOLDER / 'frozen-downloads.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'exact_frozen_downloads': len(rows), 'all_hashes_match': True}))


if __name__ == '__main__':
    main()
