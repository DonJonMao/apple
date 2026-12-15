# 4.24 回退与恢复演练

本次仅在独立合成 SQLite、临时浏览器和本地源码副本验证。没有对个人库或生产环境升级、降级、部署。回退有三处独立状态需要核对，分别为程序文件、SQLite 和相关工作区、各设备上的离线记录。**补丁反向检查只能证明程序文件可逆。旧程序要与升级前保存的同批数据副本配套恢复。**

## 何时停止切换

发现摘要不符、迁移中断、签发原文或载荷变化、待核对记录被误计、队列重复或数据缺失时，暂停写入及自动重试。保留当前版本、升级前备份、升级后工作区、各设备本机备份和错误日志，分别记录时间与来源。缺少可信备份时不能通过改版本号、删字段、删修订、清缓存或用旧版程序重开新库来恢复。先核对可用副本与差异，再决定可恢复的时点。

| 对象 | 这版的变化与边界 |
|---|---|
| 程序 | [源码差异](source/files.json)含新增文件，基线和最终文件摘要见 [版本记录](version.json)。旧索引、未提交资料、其他版本的交付及用户生成文件不在本轮补丁范围内 |
| SQLite | `schema_meta.schema_version` 值仍为 5，`repository_migration_revision` 从 9 升至 10，`alternate_observation_ledger` 从 1 升至 2。4.23 的 Repository 会检查高于自身能力的修订并拒绝打开。不要手工把 10 改回 9 |
| 导入与账本 | `import_batch.apple_scope_json` 记录范围，`apple_weight_decision` 保存体重冲突选择。升级可能将旧同标识冲突改为 `pending_review`，把部分重复附属行标为 `legacy_duplicate_unverified`。同值旧行原始批次身份不完整，无法仅凭当前库重建每次真实发生的次数 |
| 签发 | 旧签发保持报告 ID、创建时间、原文和冻结载荷。新版本可读旧件。旧程序能否解析新版本的计划、报告、图或练前采纳没有作为降级路径验证。回到旧快照会看不到之后新签发、订正、授权和冲突处理 |
| 手机记录 | 本机备份沿用 `1.3.0` 和原事件身份。新回执、冲突解决、反馈更新和旧页面事件语义存在差异。独立 HTML 更换代码须重新下载，恢复备份另需重新输入接收器凭据 |

## 1　先制作可恢复的数据副本

1. 暂停导入、签发、训练记录写入、接收器和后台写入任务。记下源码版本、使用的工作区和数据库路径、测试时钟与时区、最近签发 ID、最近训练与修订、待同步数量。不要把个人路径、原始数据或令牌写进公开交付包。
2. 每台设备从离线页点击“导出本机记录备份”。备份清空 token，但可能包含训练、草稿、接收器地址、冲突与待发事件，仍按私有资料保管。下载独立 HTML 仅保存页面代码，不包含这份私有记录。保留旧页面、浏览器配置和备份的对应关系。
3. 使用 SQLite backup API 从一致的只读源制作新文件。在数据区分开保留源库、只读基线备份和可写演练副本。WAL 模式下只复制主文件可能漏掉已提交事务。不要把不同时间的主文件与 `-wal`、`-shm` 混合，也不要手删日志文件。恢复用全新目录，避免残留同名伴随文件。对仍有关联的导入源、工作区配置、知识资料和媒体按同一时点另留私有副本，凭据单独保管。
4. 检查副本 `PRAGMA integrity_check` 返回 `ok`，读取 `schema_meta`、当前状态分布、修订数量与签发清单。按 ID 对可见原文与载荷逐一取散列。先从另一个新副本试读，保持基线备份不动。数据文件整体的哈希用于保管期间的校验，逻辑等价的 SQLite 备份不要求所有物理页字节相同。

## 2　复验本轮迁移与恢复

不需要产品源码，可在解压根目录直接复核[实际迁移回执](after/apple/migration.json)。下列命令只读合成数据的回执。升级前共两份旧签发，注入中断后与起点一致。升级后旧运动统计 3 行和事件 4 行保留历史，当前有效分别为 1 和 2。新库另试了体重核对、重复导入、再次重开和备份恢复。

```bash
set -euo pipefail
python -B - <<'PY'
import json
from pathlib import Path
m=json.loads(Path("after/apple/migration.json").read_text())
b=m["baseline"]
assert len(b["reports"])==2 and b["marker"]=="9"
for key in ["interrupted","restored","original"]:
    assert m[key]==b, key
for key in ["baseline","interrupted","upgraded","resolved","reopened","restored","original"]:
    row=m[key]
    assert row["integrity"]=="ok" and row["reports"]==b["reports"], key
    print(key,row["marker"],row["integrity"],row["revisions"])
for key in ["upgraded","resolved","reopened"]:
    assert m[key]["marker"]=="10"
assert m["resolved"]==m["reopened"]
for t,old,new in [("workout_statistic",3,1),("workout_event",4,2)]:
    assert b["state"][t]["active"]==old
    assert m["upgraded"]["state"][t]["active"]==new
assert sorted(m["current"])==[74,79,81]
PY
```

从源码重建请先按[合成数据重跑](replay.md)第 2–5 节执行到 C、I。`apple/base.sh after` 已调用一次 [migration.py](apple/migration.py)。如需再独立演练，沿用该会话中定义的变量和函数，在新目录执行下列命令。交付没有包含正在使用的数据库，需要**新生成的修前 I** 连同 `steps.json`、`weekend.zip` 和 `.local/healthzip.sqlite3`。

```bash
select_healthzip_tree "$CANDIDATE"
test -f "$RUN/before/apple/I/.local/healthzip.sqlite3"
test -f "$RUN/before/apple/I/steps.json"
test -f "$RUN/before/apple/I/weekend.zip"
drill="$(mktemp -d "$R/restore.XXXXXXXX")"
python -B "$A/apple/migration.py" "$RUN/before/apple/I" "$drill/migration.json"
```

脚本通过 `mode=ro` 和 SQLite backup API 制作未动备份及演练副本。Repository 在写锁下复核版本，迁移成功才提交修订标记。脚本在迁移代码完成、事务提交前注入 KeyboardInterrupt，检查自动回滚后再成功升级。随后重读两份签发、确认 80 kg、重导同包、用新连接复核，最后从备份恢复并再次核对原件。脚本在临时目录结束时释放演练库。模拟中断覆盖这一事务位置，未覆盖磁盘损坏、突然断电或全部硬件故障。

## 3　仅在独立克隆中验证程序正反应用

使用[重跑说明](replay.md)第 3 节准备好的专用会话、虚拟环境、`START`、`PATCH` 以及两个函数。下列命令新建第三个克隆。反向阶段仅操作这个克隆，既不改现有工作树也不改已经测试的候选副本。若只需回看 4.23，可直接使用已校验过的 `BASE`。

```bash
(
  set -euo pipefail
  repo_copy="$(mktemp -d "$R/reverse.XXXXXXXX")/tree"
  git clone --local --no-hardlinks --no-checkout "$REPO" "$repo_copy"
  git -C "$repo_copy" checkout --detach "$START"
  select_healthzip_tree "$repo_copy"
  verify_healthzip_tree starting
  git apply --check --whitespace=error "$PATCH"
  git apply --whitespace=error "$PATCH"
  verify_healthzip_tree final
  git apply --reverse --check --whitespace=error "$PATCH"
  git apply --reverse --whitespace=error "$PATCH"
  verify_healthzip_tree starting
  git diff --exit-code -- src tests tools app.py pyproject.toml .streamlit/config.toml
)
```

检查 [正反应用记录](checks/patch.log) 与 [最终清单](source/final-files.json)。如果补丁不适用或摘要不符，不要强制套用、丢弃未提交改动或清理他人的工作树。保留差异，回到匹配的独立起点。

## 4　按同一时点恢复与核对

1. 在隔离位置准备校验过的旧程序及其依赖。将升级前备份再复制成恢复用新库，配齐同一时点的相关工作区资料。清楚区分升级后的副本和恢复副本。避免旧接收器、已开页面或后台任务自动写入任何一份库。
2. 启动前用只读连接核对旧修订、完整性及两份旧签发。旧程序先在隔离工作区试读恢复副本，保持接收器关闭。逐步核对历史训练、组 ID、实绩、更正、可见资料范围和旧报告下载。若不一致，保留两份库及问题回执，停止切换。
3. 单列备份之后发生的变化，包括新训练、已接受但回执丢失的事件、未发事件、个人反馈、体重选择、范围许可、导入和新签发。还原旧库不会自动合并这些变化。需要保留的新版记录可用对应新版在隔离副本中只读核实。未验证通用的反向数据合并或无损降级，不能用新库行覆盖旧库，也不能通过重签替代原件。
4. 手机在空浏览器配置中核对备份，保留原配置。原页面有待发项或正在同步时不要清理缓存或替换草稿。核对场次 ID、组 ID、修订、事件 ID、冲突决定与接收端结果。回执未知时先在**原来接受请求的同一数据库状态**核实，不要换 ID 重发或把整批新版队列直接送给旧接收器。旧快照可能没有这些事件的去重记录。详见[离线回执与恢复](offline/README.md)。
5. 确认旧程序与旧资料匹配、签发原文和载荷一致、未合并变化已有清单、各设备待发状态可解释后，才可考虑恢复写入。本轮仅验证合成副本上的恢复流程。未执行真实环境切换、个人备份恢复、实机跨浏览器升级或旧程序直接写入新版库。
