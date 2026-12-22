# S0 业务路径与对账依据

起点 `f2066797`。以 `db/repository.py` 的 schema 5、迁移修订 18 为准，`healthzip_decisions_20261221.md` 中的 17 已过期。受管库还需训练、来源时态、发布和工作流迁移，单独执行 `schema.sql` 无法重建。下表是迁移前调查和验收目标，完成证据见 [阶段记录](core-rewrite.md)。

## 从入口到持久化

路径相对 `src/healthzip`，测试列省略 `test_` 和 `.py`。写事务由最外层 `repo.transaction` 或 `TrainingService._transaction` 持有，两者共用 `connection_transaction`。下表中的“命令”指这条事务路径中的 `ledger._mutate`，回执写入 `training_event.result_json`。文件、浏览器、公共知识库各自提交。

| 能力和入口 | 起点的裁决与对象 | 所有者、持久依据及消费者 | 目标归属与清理项 | 既有测试与反例 |
|---|---|---|---|---|
| 开始训练、添加动作、逐组实际。训练页、手机 | `service.start_session/add_exercise/add_set` → `_insert_session/_insert_exercise/_insert_set` → `strength_session/training_session_exercise/strength_set` | 命令，同号查摘要，`_record_effects` 记作用对象。历史、日历和建议读父子行 | 保留服务端状态与条件校验，去除入口自行推定实际组、默认值或重放成功的判断 | write_contract、write_ownership、C01 |
| 草稿、计时、完成、编辑、删除和恢复 | `workbench.execute_command`、`offline._receive` → `edit_set/delete_set/undo_event` → `ledger._write_entity` | 命令，原行条件更新，`db.training_events.append_event` 写前后像，`training_invalidation` 标记重算。独立倒计时写 `training_rest_timer` | 生命周期归服务，保留协议转换和休息派生事件，禁止客户端补新修订 | training_bridge、published_history、C02 |
| 冲突、撤销、旧请求重放 | 历史／争议页、手机核对 → `resolve_conflict`、`undo.inverse_fields` | 命令，`training_conflict` 留双方和裁决事件，`training_effect` 限定对象与修订。未决不算确认量 | 服务复核原事件、物理行、后续同字段修订，去掉只看最终值或父修订的裁决 | undo_scope、session_decisions、C04 |
| 暂停、结束、整场删除、顺序、替换、计划和条件继承 | `update_session/end_session/delete_session/reorder_exercises/replace_exercise/update_condition/update_set_target` | 命令，场次、动作及组修订，`training_condition` 版本。影响跨期比较、反馈与交换 | 服务复核所见子项、模板及条件版本，撤掉 UI 据当前行代替所见集合的行为 | session_time_invariants、exchange_observed_versions、session_copy_relations、R03 |
| 目录、别名、收藏、器械、模板、映射与媒体 | `training_page._catalog/_templates`、`service`、`catalog_import` → `exercise_catalog/equipment_instance/training_template_version` 等 | 服务事务保留定义版与偏好，媒体文件独立，目录供工作台和手机缓存。别名、收藏无训练命令回执 | 保留定义与本机媒体校验，移除 `catalog_media.reuse_media_cache` 对外层的提交 | v14_catalog、v14_install_media_cache、offline_catalog_snapshots、R28 |
| 旧力量 HTTP、手工整场、快速加组、旧 CSV／旧组更正 | `sync_server.do_POST` → `strength_log.validate_strength_session/save_strength_session/append_strength_set`；`csv_importers.import_strength_rows`、`edit_legacy_set` | 表单或导入事务，`Repository.create_strength_session/insert_strength_set`，`record_legacy_creation`。旧 CSV 直接 `insert_external` 再 `record_legacy`。整表单指纹和行次供重试和移机 | 保留无 UUID、无场次行和旧摘要，去掉 `_text` 真值吞零，收回适配器的重复写裁决 | legacy_aggregate、legacy_form_exchange、legacy_strength_csv、sync_server、R19 |
| 训练 JSON／CSV 导入、预览和分叉 | UI 与 CLI → `exchange.preview_import/import_training` → `_plan`、`exchange_receipts._Revision` | 按场事务，`training_import_record`、本地头、来源祖先与冲突供下次比较。目录单独事务 | 保留格式与谱系判定，事实仍走服务与命令，文件名或较大版本无覆盖权 | exchange_contract、exchange_fork_lineage |
| 桌面本地编辑、确认和重试 | `app.py` → `training_workbench.render_workbench` → `workbench.js` 的 `persist` 和 `pending` → `training_bridge.handle_command` | sessionStorage／localStorage 和命令分别持久化。操作号对应回执，未交付草稿留在本机 | 去掉旧页整包覆写及重绘时换依据。待发按原号，草稿按启用期、场、组和编辑来源分开 | training_entrypoint_ui、training_guard_424、R01–R04 |
| Streamlit 提前回调、旧历史编辑 | `training_page._draft_change/_legacy_history` → `Repository`、`edit_set/edit_legacy_set` | 回调自己开库，服务事务。控件与原值留在 session state | 开库核对渲染时启用期，表单按原值提交差量，移除仅凭路径开库与全字段贴新版本 | training_reliability、legacy_summary_calendar、R06–R07 |
| 日历、活动场次、详情、最近全组与翻页 | `training_bridge.build_snapshot/handle_command` → `history.session_summaries/history_as_of` | 原来日历、详情和版本各读，状态缓存供后续重绘 | 初始化后共用 `published_read`，消除跨快照拼装和事后取版本标记旧历史 | training_history_pagination、daily_history、read_snapshot、R12–R13 |
| 手机离线、丢回执、旧协议与恢复 | `offline_recorder.html` 的 `enqueue/connect/cacheSession/sendEvents` → bootstrap／inspect／事件包 → `offline.apply_event_batch`、`offline_basis` | 本机 localStorage 保存原包与输入，电脑每项事务记事件与 `training_outbox` 状态。冲突阻塞依赖项 | 保留 v1/v2、原号和前驱，去掉跨启用期比修订及错误清项。恢复逐项核对 | mobile_receipts、offline_basis、offline_finish、deferred_branches、mobile_recovery_browser、R05 |
| 工作区启用、升级、恢复、继续与退回 | app、设置、CLI、接收器 → `workspace.open_target/activate/_finish`、`Repository._migrate_schema` | 选择器锁与暂存文件，库内迁移事务，`schema_meta`、发布前缀约束所有读写 | 保留普通打开的倒退／分叉拒绝，明确恢复完好副本时识别现库结构损坏，保全现场 | workspace_edges、workspace_switching、migration、R29、C07 |
| 私人事务、发布、当前使用核验 | `PublicationConnection._commit` → `_confirm`，`dependencies.check_current_use` 写 `workflow_use_check` | 事实与 `fact_publication` 成员同事务，确认另一次短事务，选择器另存。报告只能用已确认前缀 | 嵌套用保存点，独立操作入场前拒绝嵌套，去掉子调用直接提交 | publication_boundaries、private_write_boundaries、training_transaction_ownership、R27、C06 |
| 备份、新路径恢复 | CLI → `backup_database/restore_database` → SQLite backup、`_validate_snapshot` | 只复制已提交状态，暂存验证后链接新文件。迁移与回退依靠整库含原回执 | 默认来源由工作区绑定核实身份及发布前缀，去掉只从选择器取路径。保留显式历史副本 | entry_authority、workspace_switching、R26、C03 |
| 输出周／月／自定义、分析和交换 | `review_page`、`reporting.markdown_report`、CLI、`exchange.export_training` → `exchange_codec.publish` | 文件独立发布。正式报告读取原件，CSV 与 `.legacy.json` 联合供预览、回读 | 统一 `workspace.check_output`，去掉直接写目标和无恢复依据的两次替换 | current_window_report_ui、exchange_contract、R24–R25、R30、C05 |
| Apple ZIP 检查、流式导入、类别补扫 | 设置、CLI → `apple_zip.inspect_zip`、`apple_xml.import_apple_zip/_import_stream` | 导入事务与逐项保存点，`import_batch`、`apple_scope_json`、样本、运动及子项供重导和统计 | 同一次私有副本检查、摘要、解析，去掉二次按名开源及全无效仍成功退出 | import_and_analysis、apple_evidence、R14、R23 |
| JSON、JSONL、目录与 HTTP 增量 | `sync_server._inbox_path`、CLI、设置 → `incremental.import_json_payload/import_jsonl_file/sync_folder` → `sync_order.decide`、`source_writes` | 收件文件独立，业务事务留 `ingest_event/sync_event_receipt` 与修订，`sync_file` 保存连续前缀，待核码绑定旧头 | 保留版本、前驱、人工决定，去掉未知非空对象吞入成功及越过坏行的进度 | incremental_identity、incremental_replay、source_contract、R18 |
| 身体／主观／营养 CSV、当日状态 | CLI 与设置 → `csv_importers._import_observations`，`state_log.save_state` | Repository 写 `body_measurement/subjective_log/nutrition_day`。体重、主观修订供身体与练前读取，保留营养原记录 | 原格式与原值保留，时点判定归来源读取，去掉绕开截止的统计 | csv_import、typed_source_queries、R22 |
| 身体、总览、详情、回顾、质量和诊断 | `workspace_summary/workspaces/body_metrics/observations/v13` → `temporal_schema.samples_as_of/current_source_rows`；`quality.coverage`、`importers.diagnostic.diagnose` | 读 `source_revision`、训练历史及原始批次，缓存依赖不同。供图表、明细、MetricResult 与报告 | 统一选版、排除和镜像，删除页面分散去重、直接数已删组和只随事实刷新的批次缓存，保留原文查看 | apple_history_424、health_change_cache、confirmed_strength_window、R08–R11、R15–R17、R20–R22 |
| 运动更正、独立来源、睡眠分夜 | 设置核对、运动日历、身体 → `apple_intervals.visible_intervals`、`apple_measurements`、`apple_history.visible_children` | 来源事务保留父子证据和人工选择，`sleep_main_selection` 另记睡眠选择。读取服务于统计及身体关联 | 保留专用规则，取消先按窗口截掉更正、镜像重复参与重叠裁决 | apple_intervals、apple_identity_decisions、shared_sleep_windows、sleep_episode_selection |
| 练前、逐组建议、身体关联、客观对照与跟进 | `training.current.current_advice/objective_comparison`、`advice.freeze_candidate`、`workflows.service.run_workflow` | 独立运行、冻结事务，`analysis_run/workflow_run/current_training_advice/training_recommendation` 及行动反馈供复查 | 使用同截止历史，保留条件继承、候选权限和原公式，禁用当前模板补旧条件 | daily_advice_contract、current_advice_publication、analysis_workflow_runs、sleep_strength_report |
| 周月签发、按 ID 重开、证据跳转、解释 | 复盘、报告任务 → `period_report.create_report/load_report/explain_month`、`report_catalog` | 签发事务绑定 `joint_period_report/month_archive/month_request`，按请求查原回执，解释尝试单独持久化 | 移除以当前重算代替原件的可能，保留自定义回顾、原字节和证据缺口 | month_decisions、report_month_identity、report_publication_integrity、committed_report_snapshot |
| 公共资料、引用权利与外发同意 | `workflows.evidence.retrieve`、`knowledge.store`、设置同意与解释任务 | Source／Theory 独立库与公开资料文件，私人库保留使用依据。当前许可影响展示 | 继续隔离私人事实、公开索引及网络授权。未知投递先查证，禁止自动再发 | v15_rights_usage、frozen_reading_rights、async_explanation_consent |

## 不能丢失的语义

- 身份包括工作区 UUID、启用代次、物理文件、所有者、设备、请求号及摘要。保留 `session_uuid`、动作实例 ID、`set_uuid`、旧整数主键与对应关系。数字文本 UUID 不能按行号重新解释。两组同为 60 kg × 8 仍独立，前者 RIR 0、后者未知。
- 保留原动作名、定义与模板版本、器械实例和设置、顺序、侧别、行程、负荷单位和方向、单只或总重、次数口径、时长秒、距离米、休息来源。保留原精度与原始时间偏移。区分未传、清空、0、未知，组 RPE 与整场反馈分开，`notes` 与 `feedback.notes` 分开。计划、草稿、热身、完成、跳过、中止、软删除及争议各有资格要求。
- 保留原始类型、时间、单位、设备、来源命名空间、元数据顺序及同名项、上游标识、版本、前驱、原始批次和人工决定。严格历史先核实发布时间，再按版本处理更正删除，最后裁剪本地半开窗口。回顾读当前有效修订。滚动时长与日历日分开，未知可见时间保持未知。
- 保存 `event_id`、`base_revision`、前后像、作用对象、子事件、撤销目标、原回执、冲突与解决依据。发生、记录、确认发布时间分开。保留 `published_us` 微秒精度、发布成员及顺序。已提交待确认时原号核验，不作未保存重录。
- 指标保留样本身份、窗口、分母、覆盖、质量、限制、证据与算法版本。正式签发保留对象 ID、原始正文、引用、参数和回执。历史缺失的 UUID、条件或可见时间不推算。C01–C07 为兼容项，R01–R30 依独立预期纠错，历史证据不足的旧值仅保留原状。

## 路径复核

静态反查 `commit/rollback`、连接上下文、SQL 写表、`write_text/write_bytes/replace`、`ZipFile`、`cached`、`localStorage/sessionStorage`。除表内主链，还需分别核对 `analytics.v13`、`training.current/sequence_review`、`advice`、`workflows.report_objects/period_report/service` 的事务归属。可选输出还包括 `advice`、`knowledge.__main__`、`science.__main__/research`、`catalog_import` 和 `catalog_media.offline_package`。选择器、偏好、接收箱和按摘要保存的公开媒体有独立的文件边界。

在临时 HOME 用 `sys.setprofile` 和 `threading.setprofile` 观察下列 pytest 入口，共 13 个参数化用例通过。调用次数仅说明实际进入路径，不能视为已提交行数或新增覆盖。

| 复跑用例名（省略 test_） | 同次运行观察 |
|---|---|
| batch_order_atomicity_lost_response_retry_and_explicit_repeat、reverse_only_the_selected_edit_and_retry、offline_batch_replay_after_lost_response_no_duplicate_real_sets | `handle_command` 与 `execute_command` 各 6 次，`apply_event_batch` 2 次，`inverse_fields` 3 次。整组运行 `_mutate` 34 次、`append_event` 27 次 |
| form_resubmission_after_transfer_cannot_revive_or_duplicate | `save_strength_session` 6 次，`export_training`、`exchange_codec.publish`、`import_training` 各 2 次 |
| stream_import_persists_supported_data_and_is_idempotent、unreadable_line_keeps_checkpoint_and_processes_later_records | `inspect_zip` 与 `_import_stream` 各 2 次，`import_jsonl_file` 15 次，`sync_order.decide` 26 次 |
| unconfirmed_month_is_not_readable_by_request_address_or_id、restore_then_switch_back_refuses_old_exporters_before_inbox | `_issue_report` 5 次，`load_report` 7 次，`backup_database` 4 次，`restore_database` 1 次。整组运行 `_confirm` 41 次 |
