# HealthZIP 4.23 升级、故障恢复与回滚

**退回 4.22 时，用旧程序打开升级前备份的工作副本。保留升级后的库及其新增记录。** 4.22 实测会拒绝迁移标记为 9 的库，返回 `database_schema_newer_than_application`。反向应用源码补丁不会降级数据库。请勿修改版本标记、删列、手工改写修订或把旧应用直接覆盖到升级环境。

下文依据候选 06。验证使用独立合成库，未读取或迁移生产数据。包内只含复跑脚本、合成输入与验收材料，没有可直接恢复的用户数据库。

## 升级前保留可恢复的起点

1. 在当前工作区设置中核对 SQLite 路径和分析时区。记录程序版本、工作区配置、正在进行的场次与计划、最近完成组、代表性历史报告编号和下载摘要。备份现有未提交代码与必要的本地配置，单独保存，限制访问。不要把数据库、凭证、私人资料或备份放入交付目录。
2. 完成或保留尚未写入库的输入，停止所有应用进程、导入和增量同步。SQLite 使用 WAL 模式，单独复制仍有写入的主文件可能漏掉已提交的数据。优先用 SQLite 备份接口生成一致副本，保留原库及现有旁文件。若使用文件级快照，确保整套文件来自同一个停止写入的时间点。
3. 记录备份时间、文件大小与 SHA-256。检查备份完整性，在另一个空目录恢复工作副本，使用对应旧程序核对上述训练和报告。保留一份不参与升级的备份。检查失败或待升级库标识不符时先查明原因。

以下示例使用只读连接打开指定的现存 SQLite 文件，在全新的目录生成检查过的备份。仅在获准的隔离环境执行，`DB` 指向源副本，`SNAPSHOT` 是尚不存在的目录。误填路径会中止。此操作只备份 SQLite 已提交的数据，浏览器草稿、外部文件与设置需独立保留。

```bash
python - "$DB" "$SNAPSHOT" <<'PY'
import hashlib, sqlite3, sys
from contextlib import closing
from pathlib import Path

src = Path(sys.argv[1]).resolve(strict=True)
dest = Path(sys.argv[2]).resolve()
dest.mkdir(mode=0o700, exist_ok=False)
target = dest / "healthzip.sqlite3"
with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as reader:
    meta = dict(reader.execute("SELECT key, value FROM schema_meta"))
    with closing(sqlite3.connect(target)) as writer:
        reader.backup(writer)
        if writer.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("integrity_check failed")
        if writer.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("foreign_key_check failed")
        if dict(writer.execute("SELECT key, value FROM schema_meta")) != meta:
            raise RuntimeError("schema_meta mismatch")
with target.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
print(meta.get("schema_version"), meta.get("repository_migration_revision"))
print(target.stat().st_size, digest)
PY
```

示例需要 Python 3.11 或以上。备份检查或输出摘要失败时，隔离本次输出，改用新目录重试。恢复时也用空目录，避免旧的 `-wal`、`-shm` 与另一份主文件混用。

## 在副本上升级

在独立的 4.23 环境中明确选择待升级的工作副本。先关闭自动同步及真实模型接入。由应用正常打开工作区即触发迁移，无需手工执行修改表结构的 SQL。核验通过后才使用该升级副本继续工作，保留旧版环境和升级前备份。

| 核对点 | 4.22 | 4.23 |
|---|---|---|
| `schema_meta` 中的 `schema_version` | 5 | 5 |
| `schema_meta` 中的 `repository_migration_revision` | 8 | 9 |
| `subjective_log.action_scope_json` | 无该列 | 新增可空 TEXT。旧行保持 NULL，表示未记录动作关联 |
| 练前回顾签发 | `session-pretraining-review-1.9.0` | 新签发为 `session-pretraining-review-1.10.0`，旧签发保留 |

`src/healthzip/db/repository.py` 中的 `Repository` 在取得 `BEGIN IMMEDIATE` 写锁后再次检查版本。所有迁移成功才写入修订标记并提交。`src/healthzip/db/temporal_schema.py` 的 `migrate_temporal` 在原有快速返回判断前增列，更新主观记录的插入和更新触发器。新修订保存动作关联，旧修订的 JSON 保持原样。缺失关联时不能推定动作不受影响。

检查升级前后副本时，可通过 SQLite 只读连接执行以下查询。先确认 4.22 的两项标记为 5 和 8，再确认 4.23 为 5 和 9。检查新增列和两条触发器是否包含 `action_scope_json`。在尚未新增记录时，核对源修订的编号和原始内容、计划与工作组修订、签发编号和下载字节。只读重开历史不应增加分析、训练或签发事件。

```sql
PRAGMA integrity_check;
PRAGMA foreign_key_check;
SELECT key, value FROM schema_meta
 WHERE key IN ('schema_version', 'repository_migration_revision');
PRAGMA table_info(subjective_log);
SELECT name, sql FROM sqlite_master WHERE type = 'trigger'
 AND name IN ('ledger_subjective_log_insert', 'ledger_subjective_log_update');
```

## 出错后如何恢复

- **迁移中断或异常。** 停止写入并保留故障副本和去敏错误信息。应用在迁移异常时回滚事务并关闭连接。检查磁盘空间、写权限、其他写入进程与 SQLite 完整性。修复原因后，从已核验的升级前备份再生成一份工作副本重试。若出现版本过新错误，先确认程序与库是否匹配，不能靠改小标记绕过。完整性异常、标记和列不一致的库应保留隔离。
- **升级完成后决定退回。** 先停止 4.23 的写入和同步，另做一份升级后的一致快照并记录时间及摘要。以旧环境打开升级前备份恢复出的新副本。确认预期的旧标记、完整性、最近工作组及计划、历史签发编号与下载摘要后，再切换工作区。只保留一个活动写入端。
- **升级后已有新记录。** 升级前备份不含之后新增或订正的组、问卷回答、计划变更、同步记录和报告。按工作区、批次、场次、组标识及修订列出差异，保留 4.23 副本供核对或恢复使用。未验证将新增记录自动降级或合并回旧库。若这些数据必须继续使用，先在兼容的新版副本中恢复并核对。不要在未核清差异时重复导入、重放采纳请求或拼接两份库的表。

## 已验证的边界

| 情况 | 实测结果与证据 |
|---|---|
| 真实 4.22 代码创建合成库后升级，再由旧程序打开预留备份 | [迁移回执](train/compat.json) 中 `old_hash`、`upgraded_hash`、`restored_hash` 相同，均为 `792ec32435a32cf4a76fee26da3368eb23b47505f8060e699356d46b17746899`。这是按键排序规范化的旧练前回顾 JSON 摘要，不能用作整个数据库文件摘要。 |
| 旧许可和原有不适报告 | 原回顾保留，当前状态为 `stale`。旧采纳请求返回错误，记录一次拒绝，目标组不变，成功写计划事件为 0。新签发保留右肩不适原话并暂停进阶。见 [验证脚本](train/scripts/compat.py)、[原始记录](train/compat/original.json.gz) 和 [新签发](train/compat/refreshed.json.gz)。 |
| 迁移中故障 | 在模拟旧结构的临时库中，注入重建触发器失败，回滚后新增列不存在。解除故障重开成功，旧修订原文不变，新修订包含关联字段。见 [故障注入测试](source/files/tests/integration/test_action_scope_423.py) 和 [专项日志](train/logs/special.log)。 |
| 旧签发副本 | 4.17 至 4.22 每版用 ordinary、W02、M01 共 18 份，另有一份 4.22 后续周报。新程序用旧库的独立副本读取，每份按原编号加载 31 次，390 和 1440 宽的历史下载均与原签发一致，阅读前后账本与内容对象摘要一致。示例见 [4.17 周报](compat/417/reopened/W02/receipt.json)、[4.22 月报](compat/422/reopened/M01/receipt.json) 和 [后续周报](compat/follow/new/next/receipt.json)。 |
| 未验证 | 真机或生产库迁移、断电、文件系统损坏、磁盘写满、旧客户端读取新增字段及数据下迁均未验证。4.22 对标记 9 的拒绝是已观测结果。上述 SQLite 备份示例为操作建议，兼容脚本实际在测试进程关闭后复制了合成库。 |

### 在隔离环境重复数据库检查

按 [训练复跑说明](train/README.md) 准备测试依赖，`D` 指向解压后的交付目录，`BASE` 和 `ROOT` 分别指向独立的修前和修后源码树，均使用绝对路径。下列脚本自行生成临时合成库，不接收现存数据库路径。

```bash
set -euo pipefail
RUN=$(mktemp -d)
export HOME="$RUN/home" TMPDIR="$RUN/tmp" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$HOME" "$TMPDIR"
for name in $(compgen -A variable HEALTHZIP_ || true); do unset "$name"; done
unset OPENAI_API_KEY ANTHROPIC_API_KEY
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
cd "$ROOT"
python -B "$D/train/scripts/compat.py" "$BASE" "$ROOT" "$RUN/compat" > "$RUN/compat.json"
python -m pytest -q tests/integration/test_action_scope_423.py::test_upgrade_preserves_unknown_old_associations_and_rolls_back_on_failure
```

## 独立还原源码

补丁基于 `feat/healthzip-monthly-v3` 的 `6560095c30386640405d8bb02d04144921d7c0a1` 及 [起始快照](source/base.json)。核对 [65 个变更文件](source/changes.txt)、[候选快照](source/candidate.json)、[正反向验证回执](source/proof.json) 及 [验证脚本](scripts/check_patch.py)。快照摘要按源码、测试和工具等清单内文件计算，不代表用户整个工作目录。

在**专用临时源码副本**中操作。保留原工作树及原有未提交文件。先核对基线，正向检查通过才应用。若只需还原已匹配候选快照的临时副本，从反向检查开始。任何不符都应停下保留差异，重新准备干净副本，避免强制覆盖。

```bash
set -euo pipefail
PATCH="$D/source/HealthZIP_4.23.patch"
cd "$COPY"
sha256sum "$PATCH"
git apply --whitespace=error --check "$PATCH"
git apply --whitespace=error "$PATCH"
git apply --reverse --whitespace=error --check "$PATCH"
git apply --reverse --whitespace=error "$PATCH"
```

| SHA-256 核对对象 | 已验证值 |
|---|---|
| 补丁 | `004ca9a1b160627e31cd44f7f77a6d8dc59394c57662b0eeee09d894a61ac94e` |
| 起始及反向还原后 | `e8641516ca58cc0e266f345d6afd23d472f7fa4134b445168cf96094653c14e2` |
| 正向应用后 | `1235ac29b60ffa0247936e0e2852799f88d200115f301e6f1fd3316ea8ca1e9f` |

实测正向与反向均通过逐文件比对。源码恢复后仍须按前述步骤选择对应版本的库副本。
