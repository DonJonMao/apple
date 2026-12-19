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
