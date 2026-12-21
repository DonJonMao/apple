"""Shape validation before mapping input cells to field names."""

import csv
import io
from collections import Counter
from unicodedata import normalize


class CSVImportError(ValueError):
    pass


def csv_rows(text):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        fields = [normalize("NFKC", key).strip().casefold() for key in next(reader, [])]
        if not fields or "" in fields:
            raise CSVImportError("CSV 第1行缺少列名")
        if len(fields) != len(set(fields)):
            duplicates = sorted(k for k, count in Counter(fields).items() if count > 1)
            raise CSVImportError(f"CSV 第1行存在重复列 {duplicates}")
        rows = []
        for cells in reader:
            if not cells:
                continue
            if len(cells) != len(fields):
                raise CSVImportError(f"CSV 第{reader.line_num}行应有{len(fields)}列，实有{len(cells)}列")
            rows.append(dict(zip(fields, cells, strict=True)))
        return rows, fields
    except csv.Error as exc:
        raise CSVImportError(f"CSV 第{reader.line_num}行列格式错误 {exc}") from exc
