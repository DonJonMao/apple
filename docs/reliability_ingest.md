# 健康导入与训练组位责任表

基线 `4cfb698e`，独立检出运行附件 `run_probes.py`，原始结果位于验收目录 `before`。下表路径相对 `src/healthzip`。所有输入均为合成记录。

|事项及修前回执|来源、身份、时间、修订|决定点、消费者、失效与失败处置|
|---|---|---|
|I01 `import/ingest_cases.json` 先后写 a80、b82、a81、b80 得到两个 a|文件和本地 REST 经 `importers/incremental`，来源种类、同步源、上游 id 决定实体，设备仅描述来源。物理行保留修订，截止读 `db/temporal_schema.samples_as_of`| `db/repository.insert_incremental_sample/workout` 按内容全表复活。两表应共用身份内的更新，歧义阻断。Apple ZIP 有独立去重与测量冲突流程。行变更经 source_revision 触发来源域、分析和缓存失效|
|I02 同上，Mobile 发出删除后仅剩 Mobile:m|与创建相同，载荷 source 不是同步授权| `_mark_deleted` 错将设备当命名空间，影响所有读者，未知实体不得触碰其他来源|
|I03 同上，320→410 仍为 320，零米与零能量变空|运动原始 JSON，按事件起止和到达时间分别判断| `_workout_from_item` 指纹缺能量，qty 遇零短路。运动核对、详情、日历、进步页消费来源修订|
|I04 同上，partial_failed 文件 completed，等长覆写仍 66|CLI 文件和 `sync_folder` 以源、路径、inode、内容或完整行偏移为依据| `import_json_file/import_jsonl_file` 持久状态应跟随批次，异常保留重试位置，前缀变更须重扫|
|I05 `import/midnight_apple.json` 开始日日历 1、详情 0，普通场为 1、1|Apple 运动 UUID、运动及统计修订，开始日本地半开窗口，完成与已知截至独立| `analytics/workouts.scoped_workout_inventory` 与 `_completed_workouts` 的结束上限不同。设置核对、身体、日历、进步与多期均需同日定位。未完成排除，能量冲突保留待核，缓存依赖运动和统计|
|I06 `import/overview_sets.json` 两卡均 2，均引 3 场，Later 排后一天显示为前一天|训练事件回放，按实际时刻和本地日期，完成场次与工作组分开| `analytics/workspace_summary` 将候选当贡献，`ui/overview` 字符排序并截日。总览、日历卡、复盘读取，训练修订使摘要失效，空集不推断未练|
|I07 `import/mass_probe.json` 同日 39 和 36 kg，来源别名倒置|健康样本与手填体重保留原始行、修订和设备协议，合格体重须为有效正值| `science/state`、`analytics/body_metrics`、摘要和 `ui/body_pages` 分别过滤与编号。统一在聚合前检查和解释，按来源域变化失效|
|I08 `import/body_w5.json` XML 排序使 0.750 变 0.800，异时最近值正常|训练原组和此前最近独立称重，日中位不替代测量| `analytics/body_questions.relative_load_observations` 同刻选第一项。W5、问题页与报告须保留并列证据，排除无法唯一确定的比值，依赖体重和训练修订|
|L01 `lift/min.json` 单日热身后 W8 为 12→9 或 8→13|训练事件、动作实例、原组 UUID、修订与原序号。按完整场次 `workflows/longitudinal.with_work_positions` 排除已知非工作位，保留缺位| `body_questions._training`、`question_context.event_training_context`、`training/sequence_review` 及同名 UI 另按原序号。W1–W8 共用问题输入，W1/W4、W5、W8 分别形成实际对照、体重比、事件对照。进步、会话复盘、周月及多期另用同组位工具。缺位、冲突和多实例不冒充唯一可比组|
|L02 `lift/order.json` 种子 0 与 1 的主句和事实 ID 不同|固定事件、场次、组位及截止，排序依训练时刻和实例顺序| `question_context` 遍历集合，`body_questions` 首选随之漂移。问题、签发正文与结构化上下文须用确定顺序并保留并列项。依赖训练和身体事件修订|

## I01–04 实施与复核

`tests/integration/test_incremental_identity.py` 首轮 13 红，其中一项故障注入在断言时误用了限制表名的 count，已改用直接 SQL。新旧增量定向 23 通过。附件 `ingest_cases.py` 六个断言均通过。

|事项|修后实测与自动断言|对照及限制|
|---|---|---|
|I01|a=81、b=80。identity_history_and_zero 在样本和运动两表逐次比活动行，回放九个已知截止。ordered_replay 穷举三个版本的六个排列，含重启、删除、重建。failed_write 测物理插入故障回滚|同值不同 ID 独立。无 ID 保留同源逻辑键更新，同批多值候选保留为 ambiguous_sync_identity，需重发明确 ID|
|I02|Mobile 发删除只剩 Scale:m。namespace_and_fallback_id 验证含分隔符的同步源、无 ID 与已知 ID 彼此隔离|源由调用方选择，删改均按同一来源种类、同步源和原始 ID。source/sourceName 是设备名。未引入跨来源授权|
|I03|320→410 被计更新，0 kcal、0 m 均保留，重复提交不生成新修订|按整个运动原值比较。activeEnergyBurned 优先于 energy，只有缺失才后备，两个字段都保留在 raw。Apple ZIP 冲突仍走独立核对|
|I04|66→67 等长重写可检出。partial_then_corrected_file 验 JSON/JSONL 部分失败、重试和修正，坏 JSON 也写文件失败状态|完整行才推进。inode、截断、等长 mtime、已读前后各 16 KiB 用于提示或自动重扫。追加中改写更早的中段不保证检出，可显式 import_jsonl_file(..., rescan=True)。未提供上游版本的历史文件应先核对新旧顺序|

增量记录可提供非负整数 `sync_version`，支持同版重放、同版不同值拒绝、旧版拒绝回退、无值删除墓碑。使用后缺少版本的改动保留失败回执。未声明该字段的旧协议按到达顺序，不能从设备软件版本或测量时间推断源修订。相同内容可安全重送当前值，但无版本数据不能证明某份旧文件比当前更新。既有重复活动身份拒绝覆盖，可通过 `importers.diagnostic.diagnose(conn)` 只读检查。

迁移仍为 schema 5，仓储标记 13→14。ingest_event 新增可空的 entity_key、sync_version、record_digest 及索引，旧行不回填。先用 `db.backup.backup_database` 备份，旧签发库可直接 `Repository(path, read_only=True)`，mode=ro，跳过迁移。可写升级在 BEGIN IMMEDIATE 内执行，旧应用拒绝打开较新标记。upgrade_backup_rollback 测试在升级完成、提交前故障，验证原标记与列回滚、备份恢复到新路径、只读拒写与两次正常启动。回退应用时用 `restore_database` 恢复升级前副本到新路径，另留升级后库和新增原始记录，不用旧程序写升级后的文件。

## L01–02 实施与复核

|事项|修后实测与自动断言|对照及限制|
|---|---|---|
|L01|附件 `probe_min` 四种热身分布均用原组 UUID 精确核对，两对均 +1 次。六种 `probe_slots` 的手选顺序复盘均为 12→13 和 8→9，缺位和中止的 W8 不再跨过中间场连第 2 组。新增 `test_work_slot_consistency` 按创建回执验证不同次数与重量的 W1、W4、W8、手选复盘，另含跳过、中止、草稿、进行中、删除和同场重复|保留原始序号、工作位和两端版本，进步页不再覆写 set_number。W1 明示该组位最近两条，手选复盘允许选不相邻两场，均不能证明训练原因。研究预指定参考仍依原协议|
|L02|附件 `probe_order` 固定库下 0、1、2、3、0 五轮 W8 主文和事实标识一致，全部进入签发正文。事件、训练、原组逆序对照输出相同，重复位置没有擅取一组|按实际训练时刻展示，同一末场的合格对并列。开始时刻并列不定先后，显示未配对原因。未声明不同库或不同截止必然同 ID|

首轮新增十项红测中包括两个夹具问题，负荷落库为文本需转数值，间隔一天使同一事件同时覆盖两场，已分别修正为显式数值及互斥事件窗口。修后工作位、问题、顺序、进步、回顾与既有跨入口定向 92 项通过。页面和问题快照沿用分析协议，product_context_version 升至 4，顺序复盘 1.2。

## I07–08 体重与负荷比

|事项|修后实测与自动断言|对照及限制|
|---|---|---|
|I07|附件 mass_probe 三项通过，同日零或负值与正常值合并后分别为 78、75 kg。test_mass_measurements 查原始值、排除原因、贡献集合及来源名。总览、体重摘要、明细、历史参考、基础资料和问题观察均用规范来源键|正值按已核验的单位转换。保留原来源名，另用来源、设备、协议、版本的稳定摘要显示短码。短码只作显示，不用于关联。若来源未提供设备或协议，不臆测同名记录来自不同秤|
|I08|附件 body_w5 四项通过，同秤或异秤同刻 75、80 kg 的两个方向均保留候选，不产生单条比值。实际问题页显示“并列”“待核”，签发月报可原样重开。新增测试另查来源修订、工作组修订、练前可见性与回看标记|异时输入正逆序均取最近 75 kg，60/75=0.8。同一本地日、截至组结束的最近一次合格实测须能唯一定位。同刻多条不推断首选，日中位数不替代实测。后补数据可回看，不能反推练前已知|

新增七项初跑全红，修后通过。体重、测量、科学与问题定向 330 项通过。首轮全测发现旧版依赖原始来源名和问题分析协议号，已分开来源名与展示标签、分析协议与产品上下文版本，复核 Apple 历史、确认流程与问题上下文等 97 项通过。工作区及问题缓存按新上下文更新，不重算已签发内容。

## I05 运动开始日

附件 midnight_apple 两个 AppTest 均能在设置中点入开始日，冲突场可选能量。开始日和两日范围均为一场，次日为零。选择时带本库运动 ID，有多场时可按时刻指定，修订变化后仍以原校验令牌为准。旧版把起止记为同刻的运动保留记录，时长仅取原值，不由日期补算。时长和整场可用能量归开始日，不按天拆分。W3 的运动心率仅取该场实际区间，不增加日历观测。

test_workout_start_window 初跑跨年和夏令时四项红，同日两项绿。修后另加跨周，详情、日历、运动进步及 W3 共同断言在结束时刻和来源修订可见时刻两者中的较晚者前 1 微秒不可见，等于时刻可见，结束日不重复。首轮定向暴露同刻起止三项兼容失败，允许非逆序原记录后旧版与新增定向 173 项通过。未修复来源本身缺失、时间倒置或未确认的冲突数值。
