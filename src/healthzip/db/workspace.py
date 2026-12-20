"""One local selector per OS user. SQLite and selector commits are recoverable separately."""
from __future__ import annotations

import fcntl
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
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
        if value["state"] == "active":
            for key in ("path", "workspace_uuid", "activation_id", "file", "generation", "timezone", "watermark"):
                if not value.get(key):
                    raise ValueError
            ZoneInfo(value["timezone"])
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


def candidates():
    paths = {DEFAULT_DB_PATH.resolve()}
    config = DEFAULT_DB_PATH.parent / "healthzip.json"
    if config.is_file():
        paths.add(Path(json.loads(config.read_text())["db_path"]).expanduser().resolve())
    return sorted(p for p in paths if p.is_file())


def _watermark(conn):
    row = conn.execute("SELECT sequence,published_at FROM fact_publication "
                       "WHERE published_us IS NOT NULL ORDER BY sequence DESC LIMIT 1").fetchone()
    return list(row) if row else [0, None]


def _verify(conn, state):
    meta = dict(conn.execute("SELECT key,value FROM schema_meta WHERE key IN "
                             "('activation_id','workspace_uuid','repository_migration_revision')"))
    if (meta.get("repository_migration_revision") != "16"
            or any(meta.get(k) != state[k] for k in ("workspace_uuid", "activation_id"))):
        raise WorkspaceError("主库身份或修订变化，请重新核对")
    sequence, published = state["watermark"]
    if sequence and not conn.execute(
        "SELECT 1 FROM fact_publication WHERE sequence=? AND published_at=?", (sequence, published)
    ).fetchone():
        raise WorkspaceError("发布水位倒退或分叉，已暂停写入")


class Binding:
    def __init__(self, path, state):
        self.path = str(path.resolve())
        self.state = state
        self.selector = selector()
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
            _verify(conn, current)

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
        return {
            "path": str(target), "file": _file(target),
            "workspace_uuid": meta.get("workspace_uuid"), "activation_id": meta.get("activation_id"),
            "revision": int(meta.get("repository_migration_revision", 0)),
            "watermark": _watermark(conn) if "fact_publication" in tables else [0, None],
            "latest": conn.execute("SELECT max(session_date) FROM strength_session "
                                   "WHERE deleted_at IS NULL").fetchone()[0],
            "counts": {t: conn.execute(f"SELECT count(*) FROM {t}" + (
                " WHERE resolved_by_event_id IS NULL" if t == "training_conflict" else ""
            )).fetchone()[0] for t in ("strength_set", "training_conflict", "training_event",
                                       "joint_period_report") if t in tables},
        }


def activate(path, timezone="Asia/Shanghai", *, expected=None, create=False, resume=None):
    """Switch under the exclusive lock. A surviving prepare record always blocks writers."""
    from .backup import backup_database

    ZoneInfo(timezone)
    pointer = selector()
    with lock(pointer.with_suffix(".lock"), exclusive=True):
        old = _read(pointer)
        if resume:
            if not old or old["state"] != "switching" or resume not in ("continue", "back"):
                raise WorkspaceError("没有可继续的切换")
            if resume == "continue":
                return _finish(old)
            old = old["previous"]
            if not old:
                raise WorkspaceError("首次启用没有前一个主库")
            path, timezone = old["path"], old["timezone"]
        elif old and (old["state"] != "active" or old["activation_id"] != expected):
            raise WorkspaceError("请先核对当前工作区及启用代次")
        target = Path(path).expanduser().resolve()
        if not target.is_file() and not create:
            raise WorkspaceError("未找到工作区，请先核对路径或明确新建")
        switch = str(uuid4())
        previous_copy = None
        if old and Path(old["path"]).is_file() and _file(Path(old["path"])) == old["file"]:
            previous_copy = str(backup_database(old["path"], pointer.parent / f"before-{switch}.sqlite3"))
        info = inspect(target) if target.is_file() else None
        if info and info["revision"] < 16:
            backup_database(target, pointer.parent / f"upgrade-{switch}.sqlite3")
        plan = {"state": "switching", "previous": old, "preserved": previous_copy,
                "path": str(target), "timezone": timezone, "source": info,
                "activation_id": switch, "generation": (old or {}).get("generation", 0) + 1}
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
    with closing(Repository(target, _switch=plan)) as repo:
        with repo.transaction(immediate=True):
            _validate_snapshot(repo.conn)
            if source and source["workspace_uuid"] not in (None, repo.workspace_uuid):
                raise WorkspaceError("副本谱系不一致")
            repo.conn.executemany("INSERT OR REPLACE INTO schema_meta VALUES(?,?)", [
                ("activation_id", plan["activation_id"]), ("selector", str(selector())),
                ("activation_source", json.dumps(source)),
            ])
    state = {**plan, "file": _file(target), "workspace_uuid": repo.workspace_uuid,
             "state": "active", "watermark": inspect(target)["watermark"]}
    state.pop("previous")
    _save(selector(), state)
    with closing(Repository(target, read_only=True)) as check:
        _verify(check.conn, active())
    return state


def check_output(database, output):
    """Do not overwrite an open database, a journal, selector or SQLite backup."""
    path = Path(output).expanduser().resolve()
    parent = selector().parent
    protected = [Path(str(Path(database).resolve()) + s) for s in ("", "-wal", "-journal", "-shm")]
    if (path.is_relative_to(parent) or path in protected
            or path.exists() and any(p.exists() and path.samefile(p) for p in protected)):
        raise WorkspaceError("导出路径与数据库或工作区设置冲突，请另选文件")
    if path.is_file():
        with path.open("rb") as handle:
            if handle.read(16) == b"SQLite format 3\x00":
                raise WorkspaceError("导出目标是数据库，请另选文件")
