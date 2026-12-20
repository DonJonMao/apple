# 唯一电脑主库与离线恢复

## 入口与写入责任

对照 0c84cd5c，schema 5 修订 15。基线 SQL 函数清单见该提交
`tests/integration/test_storage_ownership.py` 的 OWNERS，覆盖批写和动态目标。
保持 CLI、工作台、接收器及下载页，SQLite 事务是共同边界。R 编号对应执行包原始复现。

|入口与保留能力|唯一责任|应退役的决定|回归|
|---|---|---|---|
|设置、CLI、HTTP、备份|Repository、工作区选择、PublicationConnection|按会话回退默认库、缓存过期发布能力|R06、15|
|快捷、模板、自由训练、撤销|TrainingLedger、TrainingService|物理删除、删组释放条件、撤销父裁决|R01、03、05、10|
|当前、历史、练前|TrainingService 与 history|复用父行旧计数、未决组作确定值|R02、13|
|触控页、桌面、离线重发|offline_basis、offline、ledger|客户端猜裁决结果、无依据结案|R01、09、10、13|
|JSON、CSV、旧件与裁决|exchange、exchange_receipts|文件名作身份、按行提前生效|R02、03、07、08、14|
|健康文件、目录、进程调用|incremental、sync_order|用游标证明来源顺序|R04、07|
|Apple ZIP 与子测量|apple_workouts、source_writes|先用可更正时长分割身份|R11|
|周月报告、证据、历史下载|period_report、observation_followup|先选后判前期报告可见性|R12|

## 复现

测试仅用合成记录。在独立副本按执行包 baseline/README 运行，复现用例的断言方向不能作为新版通过条件。
三端脚本依赖的 load_report 需从 healthzip.workflows.period_report 导入。
永久用例运行 `python -m pytest -q tests/reliability`。参考账本只依赖标准库，
意图和期望由测试先构造，结果中的本机自增 ID 仅可用作查询索引。

## 主库与修订 16

选择器为当前系统用户的 `~/.healthzip/active.json`。初次使用可在页面初始化，或执行
`healthzip workspace-init DB`。已有库先用 `healthzip workspace-inspect DB`
与 `python tools/reliability_diagnostic.py DB` 查版本、发布时刻、未决项、场次及签发件。
工作台和接收器停写后，执行 `healthzip --db-path DB backup PRE`、`healthzip restore PRE TRIAL`。
恢复只产生新文件。在独立用户目录做迁移演练。核对后用
`healthzip workspace-activate TRIAL --timezone Asia/Tokyo` 或在设置保存工作区来启用。
工作台重开后需确认路径、时间及缺口，手机重新配对。保留旧设备待发原件和授权外的源文件，
不要将其当作已在备份内。签发原件应逐 ID 和字节核对。外部用户目录不可由数据库备份恢复。

切换之前在选择器目录保全可读的旧库和待升级目标。进程共享锁先于 SQLite 写锁，排他切换持久化
准备记录，目标检查通过后赋新代次，最后替换选择器。中断后用 `healthzip workspace-resume continue`
或 `healthzip workspace-resume back`，后者也重新分配代次。选择器或文件身份异常时须先保留现场。
不能检测整个系统连同选择器一起被回滚，断网克隆库重新相遇按分叉人工核对。
退回代码之前先在线备份升级后的全部库、另存新增记录和队列。只用旧程序打开 PRE 的恢复副本。
以请求 ID、组 UUID、来源修订和签发件 ID 核对新增差额。旧程序无法表示的口径及待核内容须留在新库，
可无损表达的记录经预览后单独导入，缺内容的摘要无法恢复原值，禁止调低修订号。

修订 14 只补 15 的来源与发布表，然后和 15 一起做增量建表。training_condition 保存不可改的原条件，
training_effect 用复合外键把组的具体修订绑定到条件，与事件共用发布凭据。老行只有迁移快照，
没有伪造的旧事件。legacy_identity 分离旧指纹和新入口 UUID。旧版发布时刻未知仍为未知。
ingest_event 两个可空列留存来源流与核对依据。fact_publication 增加实际采样时刻，单调边界另存。

若选择器损坏，先保留选择器目录与所有候选库，停止旧进程，核对文件身份、历史水位和缺口，
再用 `healthzip workspace-recover DB --timezone Asia/Tokyo` 明确恢复选择。
`workspace-init` 只新建，已有库用 `workspace-activate`。新发布逐次持有独立标识，
旧发布缺少的标识和真实确认时间不补造。时钟回拨后若复读 UTC 仍早于发布水位，
保留首次观察、发布编号和业务记录，暂停严格历史判断。校时后重开电脑工作区，
按原请求查证。确认只使用重新取得写锁后的时间，校时前的旧截止不会纳入这笔迟到记录。
若先前时钟过快，需等可信时间追上原发布水位。不要为提前显示而改写历史。

## 兼容与复现

- 旧快捷保留指纹和原始日期，新增更正沿用同一身份。无时间的历史记录不猜具体时刻。
  旧混合口径、缺少争议凭据的旧 CSV 和撤销恢复见 [训练交换](training_exchange_integrity.md)。
- 旧来源、重放与人工裁决见 [来源次序](source_order_16.md)。运动子测量以自身证据比较版本，
  不把父运动后来的修订倒填给旧测量。重新提供原件时保留重新观察的时刻。
- 旧报告按签发编号读取。新请求默认严格限制前期依据的可见时刻，显式回顾可展示后补背景。
  缺少可验证发布时间的旧依据不能用来断言训练发生在建议之后。相同截止的重印不代表新的跟进。
- 旧手机先保存本地队列和请求编号，再配对原主或确认恢复差额。失去浏览器存储且从未发出的内容
  无法由电脑补回。复核主库代次、删除预览和前驱后再处理冲突，避免用新编号重输未确认请求。
  重配时原队列与旧裁决存档，按恢复库实际回执重建冲突。缺少裁决时须重新选择，
  原先选择保留电脑端的提议不会自动采纳。若旧版缺少依据，核对整场并保存原单。
  恢复缺口须与原库或其他备份逐项核实，收起提示不会补写记录。

在隔离 HOME 与临时目录执行。R14、R15 在下列命令中指修订 14、15 的源码根目录。
OUT 为新目录，运行前创建 OUT 与 OUT/upgrade。各版本均使用合成输入。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python -m tests.reliability.trial "$OUT/fixed"
python -m tests.reliability.calendar_run "$OUT/calendar"
python -m tests.reliability.upgrade "$OUT/upgrade" "$R14" "$R15"
python -m tests.reliability.condition_upgrade "$OUT/condition" "$R14" "$R15"
python -m tests.reliability.recovery "$OUT/faults"
python -m tests.reliability.body_publication "$R14"
for case in calendar boundaries delayed; do python -m tests.reliability.body_trial "$case"; done
python tests/source_upgrade_trial.py "$R15"
python tests/training/mobile_matrix.py --output "$OUT/mobile" --legacy-root "$R15"
python tests/training/mobile_recovery_browser.py --output "$OUT/recovery" --legacy-html "$OUT/mobile/legacy.html"
```

盲测先在外部固定候选提交、树和参考模型摘要，再记录独立抽取的不同种子。
以新目录和十个十进制种子作为 trial 的位置参数，保留每步意图与观测。
