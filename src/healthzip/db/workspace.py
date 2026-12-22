"""One local selector per OS user. SQLite and selector commits are recoverable separately."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

from healthzip.config import DEFAULT_DB_PATH


class WorkspaceError(RuntimeError):
    pass


def selector():
    return Path.home() / ".healthzip" / "active.json"


@contextmanager
def lock(path, *, exclusive=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield


def _save(path, data):
    with NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        json.dump(data, out, ensure_ascii=False, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read(path):
    try:
        value = json.loads(path.read_text())
        if not isinstance(value, dict) or value.get("state") not in {"active", "switching"}:
            raise ValueError
        if (not isinstance(value["path"], str) or not Path(value["path"]).is_absolute()
                or not isinstance(value["activation_id"], str) or not value["activation_id"]
                or type(value["generation"]) is not int or value["generation"] < 1):
            raise ValueError
        ZoneInfo(value["timezone"])
        if value["state"] == "active":
            if (not isinstance(value["workspace_uuid"], str) or not value["workspace_uuid"]
                    or not isinstance(value["file"], list) or len(value["file"]) != 2):
                raise ValueError
            _check_marker(value["watermark"])
        elif value["source"] is not None:
            _check_marker(value["source"]["watermark"])
        return value
    except FileNotFoundError:
        return None
    except (KeyError, ValueError, TypeError) as exc:
        raise WorkspaceError("工作区选择器损坏，请保留原件并核对备份") from exc


def _file(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino]


def active():
    path = selector()
    value = _read(path)
    if not value:
        if path.with_suffix(".bound").exists():
            raise WorkspaceError("工作区选择器缺失，已暂停写入")
        return None
    if value["state"] != "active":
        raise WorkspaceError("工作区切换中断，请继续启用或退回后重新打开")
    target = Path(value["path"])
    if not target.is_file() or value["file"] != _file(target):
        raise WorkspaceError("主库缺失或同名文件已更换，请核对副本后重新启用")
    return value


def open_target(path=None, *, create=False):
    """Resolve a product entry without silently redirecting an explicit path."""
    target = Path(path).expanduser().resolve() if path is not None else None
    with lock(selector().with_suffix(".lock")):
        current = active()
    if current is None:
        if target is None:
            options = candidates()
            if len(options) != 1:
                raise WorkspaceError("请先用 workspace-init 或 workspace-activate 明确选择主库")
            target = options[0]
        try:
            return activate(target, create=create and not target.exists())
        except WorkspaceError:
            # A concurrent initializer may have committed our exact target.
            with lock(selector().with_suffix(".lock")):
                current = active()
            if current is None:
                raise
    if target is not None and current["path"] != str(target):
        raise WorkspaceError("指定路径与已启用主库不同。已保留原输入，请核对工作区")
    return current


def candidates():
    paths = {DEFAULT_DB_PATH.resolve()}
    config = DEFAULT_DB_PATH.parent / "healthzip.json"
    if config.is_file():
        paths.add(Path(json.loads(config.read_text())["db_path"]).expanduser().resolve())
    return sorted(p for p in paths if p.is_file())


def _check_marker(marker):
    if (not isinstance(marker, list) or len(marker) not in (2, 3)
            or type(marker[0]) is not int or marker[0] < 0
            or (marker[0] and not isinstance(marker[1], str))
            or (not marker[0] and marker != [0, None])
            or (len(marker) == 3 and (not isinstance(marker[2], str) or len(marker[2]) != 32))):
        raise ValueError("invalid_publication_watermark")


def _watermark(conn):
    # Old snapshots have only a sequence and time. Never mint an ID for them.
    token = ("publication_id" if any(r[1] == "publication_id" for r in conn.execute(
        "PRAGMA table_info(fact_publication)")) else "NULL")
    # A clock hold already has durable facts and an identity. Guard against
    # losing that prefix even before a reliable publication time is available.
    stamp = "coalesce(published_at,'pending:'||observed_at)" if token != "NULL" else "published_at"
    row = conn.execute(f"SELECT sequence,{stamp},{token} FROM fact_publication "
                       f"WHERE {stamp} IS NOT NULL ORDER BY sequence DESC LIMIT 1").fetchone()
    if not row:
        return [0, None]
    return list(row if row[2] else row[:2])


class _MissingPublication(WorkspaceError):
    """The expected publication is absent from this particular SQLite view."""


def _verify_marker(conn, marker):
    sequence, published, *token = marker
    if sequence and not conn.execute(
        "SELECT 1 FROM fact_publication WHERE sequence=? AND (published_at=? OR 'pending:'||observed_at=?) "
        "AND publication_id IS ?",
        (sequence, published, published, token[0] if token else None),
    ).fetchone():
        raise _MissingPublication("发布水位倒退或分叉，已暂停写入")


def _verify(conn, state, *, upgrading=False):
    from .repository import REPOSITORY_MIGRATION_REVISION

    meta = dict(conn.execute("SELECT key,value FROM schema_meta WHERE key IN "
                             "('activation_id','workspace_uuid','repository_migration_revision')"))
    if (meta.get("repository_migration_revision") != str(REPOSITORY_MIGRATION_REVISION)
            and not (upgrading and meta.get("repository_migration_revision") in {"16", "17"})
            or any(meta.get(k) != state[k] for k in ("workspace_uuid", "activation_id"))):
        raise WorkspaceError("主库身份或修订变化，请重新核对")
    _verify_marker(conn, state["watermark"])


class Binding:
    def __init__(self, path, state):
        self.path = str(path.resolve())
        self.state = state
        self.selector = selector()
        self.upgrading = False
        self.check(state)

    def check(self, current):
        if (current or {}).get("activation_id") != (self.state or {}).get("activation_id") or (
                current and (current["path"] != self.path or current["generation"] != self.state["generation"])):
            raise WorkspaceError("工作区已切换，请重开页面或接收器，旧请求不会转投新库")

    @contextmanager
    def hold(self):
        with lock(self.selector.with_suffix(".lock")):
            self.check(active())
            yield

    def verify(self, conn):
        if self.state:
            current = active()
            self.check(current)
            try:
                _verify(conn, current, upgrading=self.upgrading)
            except _MissingPublication:
                # A WAL transaction keeps its original view even after another
                # writer advances the selector. Prove both ends of that history
                # in one fresh view. Never reopen or advance the caller's view.
                if not conn.in_transaction or self.upgrading:
                    raise
                prefix = _watermark(conn)
                if prefix[0] >= current["watermark"][0]:
                    raise
                uri = Path(self.path).as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True)) as latest:
                    latest.execute("BEGIN")
                    _verify(latest, current)
                    _verify_marker(latest, prefix)

    def reconcile(self, conn):
        # SQLite confirmation may have committed just before process exit.
        # Verify the existing prefix again under both locks before advancing it.
        if self.state and _watermark(conn) != self.state["watermark"]:
            with self.hold():
                self.confirmed(conn)

    def confirmed(self, conn):
        if self.state:
            with lock(self.selector.with_suffix(".watermark"), exclusive=True):
                current = active()
                self.check(current)
                self.verify(conn)
                _save(self.selector, {**current, "watermark": _watermark(conn)})


def inspect(path):
    """Read-only comparison, including legacy backups. Do not run migrations here."""
    target = Path(path).expanduser().resolve()
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        meta = dict(conn.execute("SELECT key,value FROM schema_meta"))
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        columns = {r[1] for r in conn.execute("PRAGMA table_info(strength_session)")}
        latest = None
        if "session_date" in columns:
            sql = "SELECT max(session_date) FROM strength_session"
            latest = conn.execute(sql + (" WHERE deleted_at IS NULL" if "deleted_at" in columns else "")).fetchone()[0]
        return {
            "path": str(target), "file": _file(target),
            "workspace_uuid": meta.get("workspace_uuid"), "activation_id": meta.get("activation_id"),
            "revision": int(meta.get("repository_migration_revision", 0)),
            "watermark": _watermark(conn) if "fact_publication" in tables else [0, None],
            "latest": latest,
            "counts": {t: conn.execute(f"SELECT count(*) FROM {t}" + (
                " WHERE resolved_by_event_id IS NULL" if t == "training_conflict" else ""
            )).fetchone()[0] for t in ("strength_set", "training_conflict", "training_event",
                                       "joint_period_report") if t in tables},
        }


def _prepare_recovery(pointer, target):
    """Only explicit recovery can leave a damaged main in place without a SQLite backup."""
    from .backup import DamagedSnapshot, check_recovery_snapshot

    if not target.is_file():
        raise WorkspaceError("请先核对恢复副本")
    try:
        old = active()
    except WorkspaceError:
        old = None
    else:
        if not old or target.samefile(old["path"]):
            raise WorkspaceError("恢复须指定独立副本，请先核对当前工作区")
        try:
            check_recovery_snapshot(Path(old["path"]), pointer.parent)
        except DamagedSnapshot:
            pass
        else:
            raise WorkspaceError("当前主库可用，请使用正常启用流程")
    check_recovery_snapshot(target, pointer.parent)
    if pointer.is_file():
        saved = pointer.with_name(f"selector-{uuid4()}.bak")
        with saved.open("xb") as output:
            output.write(pointer.read_bytes())
            output.flush()
            os.fsync(output.fileno())
    return old["generation"] if old else 1


def activate(path, timezone="Asia/Shanghai", *, expected=None, create=False, resume=None, recover=False, settings=False):
    """Switch under the exclusive lock. A surviving prepare record always blocks writers."""
    from .backup import _copy
    from .repository import REPOSITORY_MIGRATION_REVISION

    ZoneInfo(timezone)
    pointer = selector()
    with lock(pointer.with_suffix(".lock"), exclusive=True):
        if recover:
            if create or resume:
                raise WorkspaceError("恢复须单独指定已有副本")
            generation = _prepare_recovery(pointer, Path(path).expanduser().resolve())
            old = None
        else:
            generation = 0
            old = _read(pointer)
        if resume:
            if not old or old["state"] != "switching" or resume not in ("continue", "back"):
                raise WorkspaceError("没有可继续的切换")
            if resume == "continue":
                return _finish(old)
            plan, old = old, old["previous"]
            if not old:
                # Never remove a database or journal on cancellation. Keep the
                # entire interrupted plan, including its original path.
                if plan["source"] is not None or plan["generation"] != 1:
                    raise WorkspaceError("首次启用已有副本没有前一个主库，请核对后继续")
                pointer.with_suffix(".bound").unlink(missing_ok=True)
                pointer.replace(pointer.with_name(f"cancelled-{uuid4()}.json"))
                return {"state": "cancelled", "path": plan["path"]}
            path, timezone = Path(old["path"]), old["timezone"]
            if not path.is_file() or _file(path) != old["file"]:
                raise WorkspaceError("退回副本已变化，请先核对备份")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
                # A restart on the same path may already have committed its new ID.
                current = old
                if str(path) == plan["path"] and inspect(path)["activation_id"] == plan["activation_id"]:
                    current = plan
                _verify(conn, {**old, "activation_id": current["activation_id"]}, upgrading=True)
        elif old and (old["state"] != "active" or old["activation_id"] != expected):
            raise WorkspaceError("请先核对当前工作区及启用代次")
        target = Path(path).expanduser().resolve()
        if (old and not resume and not create and old["path"] == str(target)
                and (settings or old["timezone"] != timezone) and target.is_file() and old["file"] == _file(target)):
            # A display preference cannot invalidate an outstanding mobile queue.
            with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as conn:
                _verify(conn, old, upgrading=True)
            if old["timezone"] == timezone:
                return old
            state = {**old, "timezone": timezone}
            _save(pointer, state)
            return state
        if create and (target.exists() or any(Path(str(target)+suffix).exists()
                                               for suffix in ("-wal", "-shm", "-journal"))):
            raise WorkspaceError("新建路径已有数据库或日志，请核对已有库")
        if not target.is_file() and not create:
            raise WorkspaceError("未找到工作区，请先核对路径或明确新建")
        switch = str(uuid4())
        previous_copy = None
        if old and Path(old["path"]).is_file() and _file(Path(old["path"])) == old["file"]:
            proof = {**old, "activation_id": current["activation_id"]} if resume else old
            previous_copy = str(_copy(old["path"], pointer.parent / f"before-{switch}.sqlite3", proof))
        info = inspect(target) if target.is_file() else None
        if info and info["revision"] < REPOSITORY_MIGRATION_REVISION:
            _copy(target, pointer.parent / f"upgrade-{switch}.sqlite3")
        plan = {"state": "switching", "previous": old, "preserved": previous_copy,
                "path": str(target), "timezone": timezone, "source": info,
                "activation_id": switch, "generation": (old or {}).get("generation", generation) + 1}
        _save(pointer, plan)
        pointer.with_suffix(".bound").touch(mode=0o600)
        return _finish(plan)


def _finish(plan):
    from .backup import _validate_snapshot
    from .repository import Repository

    target = Path(plan["path"])
    source = plan["source"]
    if source and (not target.is_file() or _file(target) != source["file"]):
        raise WorkspaceError("待启用副本已改变")
    if not source:
        if not target.exists() and "created_file" not in plan:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                f = os.fstat(out.fileno())
                plan = {**plan, "created_file": [f.st_dev, f.st_ino]}
                _save(selector(), plan)
        if not target.is_file() or ("created_file" in plan and _file(target) != plan["created_file"]):
            raise WorkspaceError("新建文件已变化，请保留现场并核对路径")
        # SQLite rolls an interrupted first migration back to an empty schema.
        # Only resume that empty file when we recorded its physical identity.
        with closing(sqlite3.connect(target.as_uri() + "?mode=rw", uri=True)) as conn:
            empty = not conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        if not (empty and "created_file" in plan) and (
                empty or inspect(target)["activation_id"] != plan["activation_id"]):
            raise WorkspaceError("新建路径出现另一份数据库，请核对后重新选择")
    with closing(Repository(target, _switch=plan)) as repo:
        with repo.transaction(immediate=True):
            _validate_snapshot(repo.conn)
            if source:
                _verify_marker(repo.conn, source["watermark"])
                if (source["workspace_uuid"] not in (None, repo.workspace_uuid)
                        or source["activation_id"] not in (None, repo.activation_id)
                        and repo.activation_id != plan["activation_id"]):
                    raise WorkspaceError("副本谱系或启用代次不一致")
            repo.conn.executemany("INSERT OR REPLACE INTO schema_meta VALUES(?,?)", [
                ("activation_id", plan["activation_id"]), ("selector", str(selector())),
                ("activation_source", json.dumps(source)),
            ])
    state = {**plan, "file": _file(target), "workspace_uuid": repo.workspace_uuid,
             "state": "active", "watermark": inspect(target)["watermark"]}
    state.pop("previous")
    state.pop("created_file", None)
    _save(selector(), state)
    with closing(Repository(target, read_only=True)) as check:
        _verify(check.conn, active())
    return state


def exchange_journal(path):
    return path.parent / (".healthzip-pair-" + hashlib.sha256(os.fsencode(path.name)).hexdigest())


def check_output(database, output, *, pair=False):
    """Check the final basename and physical aliases before staging and again before publish."""
    target = Path(output).expanduser()
    path = target.parent.resolve() / target.name
    if database is None:
        database = (active() or {}).get("path", DEFAULT_DB_PATH)
    db = Path(database).expanduser().resolve()
    if (path == db or path.name.endswith(("-wal", "-journal", "-shm"))
            or path.is_relative_to(selector().parent.resolve())
            or ".healthzip-views" in path.parts
            or any(part.startswith(".healthzip-pair-") for part in path.parts)
            or path.parent.name == ".local" and path.name in {"healthzip.json", "sync_token"}
            or path.is_symlink()
            or path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise WorkspaceError("导出路径与数据库或工作区设置冲突，请另选文件")
    if not pair:
        main = path.name.removesuffix(".legacy.json")
        if (os.path.lexists(exchange_journal(path))
                or os.path.lexists(str(path) + ".legacy.json")
                or main and main != path.name and (os.path.lexists(path.with_name(main))
                                                    or os.path.lexists(exchange_journal(path.with_name(main))))):
            raise WorkspaceError("导出路径涉及训练交换文件及旁件，请另选文件")
    if path.is_file():
        with path.open("rb") as handle:
            if handle.read(16) == b"SQLite format 3\x00":
                raise WorkspaceError("导出目标是数据库，请另选文件")
    return target


@contextmanager
def staged_output(database, output, *, suffix=None):
    """Publish one file after the caller has closed and verified its staged bytes."""
    target = check_output(database, output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / ("output" + (suffix or target.suffix))
        yield staged
        staged.chmod(0o600)
        with staged.open("rb") as handle:
            os.fsync(handle.fileno())
        check_output(database, target)
        staged.replace(target)
        fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_output(database, output, text):
    payload = text.encode("utf-8")
    with staged_output(database, output) as staged:
        staged.write_bytes(payload)
        if staged.read_bytes() != payload:
            raise OSError("导出文件复读不一致，未发布")
    return Path(output).expanduser()
