"""ZIP inspection and safe member discovery."""

from __future__ import annotations

import hashlib
import os
import stat
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryFile
from typing import BinaryIO, Iterator, Optional, Union
from zipfile import BadZipFile, ZipFile

from healthzip.config import ImportLimits


class UnsafeZipError(ValueError):
    pass


class _RootFound(Exception):
    """Stop parsing as soon as the actual document element is known."""


class _RootProbe:
    def start(self, tag, attributes):
        raise _RootFound(tag)

    def close(self):
        return None


def _health_data_root(zf: ZipFile, name: str) -> bool:
    """Inspect at most 1 MiB of a member without building its document tree.

    Apple exports can have an internal declaration before HealthData. Stop at
    the first element, including for a malformed body whose partial-import
    status belongs to the existing full parser. DTD/entity loading is disabled.
    """
    from lxml import etree

    parser = etree.XMLParser(
        target=_RootProbe(), resolve_entities=False, load_dtd=False,
        no_network=True, huge_tree=False,
    )
    remaining = 1024 * 1024
    with zf.open(name) as stream:
        while remaining:
            chunk = stream.read(min(4096, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            try:
                parser.feed(chunk)
            except _RootFound as root:
                return root.args[0] == "HealthData"
            except etree.XMLSyntaxError:
                return False
    return False


def apple_elements(stream):
    """Inspection and import use the same XML protections and bounded tags."""
    from lxml import etree

    return etree.iterparse(
        stream, events=("end",),
        tag=("Record", "Workout", "ActivitySummary", "ExportDate", "Correlation",
             "ClinicalRecord", "Electrocardiogram"),
        resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False,
    )


def _clear_element(elem) -> None:
    """Release element text/children and already-processed siblings."""
    elem.clear()
    parent = elem.getparent()
    if parent is not None:
        while elem.getprevious() is not None:
            del parent[0]


@dataclass
class ZipInspection:
    path: str
    file_size_bytes: int
    sha256: str
    member_count: int
    xml_member_path: Optional[str]
    xml_uncompressed_bytes: int
    total_uncompressed_bytes: int
    export_date: Optional[str]
    record_types: dict[str, int]
    node_counts: dict[str, int]
    warnings: list[str]

    def as_dict(self):
        return asdict(self)


_CHUNK = 1024 * 1024


def _sha256(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    while chunk := stream.read(_CHUNK):
        digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Union[str, Path]) -> str:
    with open(path, "rb") as source:
        return _sha256(source)


def _file_version(info: os.stat_result) -> tuple[int, ...]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _snapshot(path: Path, target: BinaryIO) -> int:
    """Capture a regular file once. No path lookup follows a successful copy."""
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise UnsafeZipError("ZIP source must be a regular file")
    version = _file_version(before)
    changed = "ZIP source changed while copying"
    copied = 0
    with path.open("rb") as source:
        if _file_version(os.fstat(source.fileno())) != version:
            raise UnsafeZipError(changed)
        while chunk := source.read(_CHUNK):
            copied += len(chunk)
            if copied > before.st_size:
                raise UnsafeZipError(changed)
            if target.write(chunk) != len(chunk):
                raise OSError("incomplete temporary ZIP write")
        target.flush()
        try:
            current = path.stat()
        except FileNotFoundError as exc:
            raise UnsafeZipError(changed) from exc
        if (copied != before.st_size or _file_version(current) != version
                or _file_version(os.fstat(source.fileno())) != version):
            raise UnsafeZipError(changed)
    target.seek(0)
    return copied


def _validate_member(info, limits: ImportLimits) -> None:
    name = info.filename
    normalized = name.replace("\\", "/")
    if (
        normalized.startswith("/")
        or PureWindowsPath(normalized).drive
        or ".." in normalized.split("/")
        or "\x00" in info.orig_filename
    ):
        raise UnsafeZipError(f"unsafe ZIP member path: {name!r}")
    if info.file_size > limits.max_member_uncompressed_bytes:
        raise UnsafeZipError(f"ZIP member exceeds size limit: {name}")
    if info.compress_size == 0 and info.file_size > 0:
        raise UnsafeZipError(f"invalid compression metadata: {name}")
    if info.compress_size and info.file_size / info.compress_size > limits.max_compression_ratio:
        raise UnsafeZipError(f"ZIP member compression ratio exceeds limit: {name}")
    # external_attr high mode bits may identify symlinks.
    if ((info.external_attr >> 16) & 0o170000) == 0o120000:
        raise UnsafeZipError(f"symlink-like ZIP member rejected: {name}")


def _find_xml(zf: ZipFile) -> str:
    candidates = []
    for info in zf.infolist():
        if info.filename.lower().endswith(".xml"):
            candidates.append(info.filename)
    if not candidates:
        raise ValueError("ZIP does not contain an XML export")
    # Names can be localized or decoded differently by ZIP producers. Prefer
    # the conventional basename only when it actually contains HealthData;
    # export_cda.xml and unrelated XML are different documents.
    candidates.sort(key=lambda name: name.replace("\\", "/").rsplit("/", 1)[-1].lower() != "export.xml")
    for name in candidates:
        if _health_data_root(zf, name):
            return name
    raise ValueError("ZIP does not contain a HealthData XML root within the inspection limit")


@contextmanager
def open_apple_zip(
    path: Union[str, Path], limits: Optional[ImportLimits] = None,
) -> Iterator[tuple[ZipFile, ZipInspection]]:
    """Keep one private, seekable ZIP alive through validation and consumption."""
    path = Path(path)
    limits = limits or ImportLimits()
    with TemporaryFile(prefix="healthzip-apple-") as captured:
        size = _snapshot(path, captured)
        digest = _sha256(captured)
        try:
            with ZipFile(captured) as archive:
                infos = archive.infolist()
                if len(infos) > limits.max_members:
                    raise UnsafeZipError("ZIP has too many members")
                total = 0
                for info in infos:
                    _validate_member(info, limits)
                    total += info.file_size
                if total > limits.max_total_uncompressed_bytes:
                    raise UnsafeZipError("ZIP total uncompressed size exceeds limit")
                member = _find_xml(archive)
                yield archive, ZipInspection(
                    str(path), size, digest, len(infos), member, archive.getinfo(member).file_size,
                    total, None, {}, {}, [],
                )
        except BadZipFile as exc:
            raise UnsafeZipError(f"invalid ZIP file (SHA-256 {digest}, {size} bytes)") from exc
        except BaseException as exc:
            exc.add_note(f"Apple ZIP SHA-256 {digest}, {size} bytes")
            raise


def inspect_zip(path: Union[str, Path], limits: Optional[ImportLimits] = None) -> ZipInspection:
    """Inventory is for standalone inspection. Import streams its own record counts."""
    from lxml import etree

    with open_apple_zip(path, limits) as (archive, inspection):
        nodes, types = inspection.node_counts, inspection.record_types
        with archive.open(inspection.xml_member_path) as stream:
            try:
                for _, elem in apple_elements(stream):
                    nodes[elem.tag] = nodes.get(elem.tag, 0) + 1
                    if elem.tag == "Record":
                        typ = elem.get("type", "")
                        types[typ] = types.get(typ, 0) + 1
                    elif elem.tag == "ExportDate":
                        inspection.export_date = elem.get("value")
                    _clear_element(elem)
            except etree.XMLSyntaxError as exc:
                inspection.warnings.append(f"XML pre-scan incomplete: {str(exc)[:300]}")
        return inspection
