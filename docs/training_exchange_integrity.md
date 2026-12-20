# 训练文件的核对、迁移和恢复

交换文件只供迁移、核对与补录。它不启用或切换工作区。传送前保留原数据库在线备份、原文件及仍在手机上的输入。文件含私人信息，收件人应先核对来源。摘要只能检出传输差异，无法认证作者或判断两次训练谁真实执行过。

## 入口与写入责任

| 入口 | 唯一责任 | 保留与淘汰 | 合成回归 |
|---|---|---|---|
| 单场、全量、选场导出 | `exchange._export_snapshot` | 同一事务读取版本、冲突、定义、原组和来源边。阻断未决场次，列出原因，其他场次独立导出 | `test_unsettled_branch_never_relayed_as_fact` |
| JSON、CSV 和旧记录旁件 | `exchange_codec` | 交换 1.4.0 保留原组条件和原始值，按场次核对成员、空值、来源和摘要。取消 CSV 按父动作重建原组的路径。文件临时写入、复读后发布，主件绑定旁件字节 | `test_csv_shape_and_tail_preserve_unknowns_and_restrictions`、`test_a_changed_file_or_sidecar_cannot_satisfy_previous_preview` |
| 预览与导入 | `exchange._plan`、`import_training` | 在写锁内重核文件、主库代次、父子版本、未决集合和接收头。原始力量 CSV 复用已读取的记录。来源凭据只属于目标实体 | `test_preview_binds_the_input_and_target_read_set` |
| 采纳、保留、两支均保留 | `exchange._review_structure`、`_apply_structure` | 复用训练冲突及实际写入事件。采纳来源时退出旧分支并软删其组，两支均保留时拆成独立位置。动作名不参与身份判定 | `test_replacement_resolution_is_a_graph_decision` |
| 恢复、改时间与补组 | `_apply_session_revision`、`_import_children` | 一场一次提交。核验连续前态，允许一次恢复并补组。整体移动时间窗口时先包住新旧时刻，再按最终组收紧。投递中断不会推进接收头 | `test_window_shift_and_actual_time_are_one_candidate`、`test_interrupted_delivery_of_restore_and_new_group_is_atomic` |
| 来源与本机修订 | `exchange_history`、`exchange_receipts` | 只有完整连续边和本机版本共同授权更新。沿用旧凭据，增加谱系、代次和上游收据摘要。重命名不能解除未决 | `test_exchange_fork_lineage.py`、`test_exchange_observed_versions.py` |

## 使用顺序

1. 先在隔离副本演练。工作台展开“训练 CSV / JSON 导入导出”并预览。命令行可运行 `healthzip --db-path desktop.db training-import session.json --preview`，核对目标工作区、原组、口径、修订、删除与分叉。将显示的核对码用在同一命令的 `--confirm-preview` 参数，执行时去掉 `--preview`。也可按原有方式直接导入证据完整的文件。
2. 核对每场结果。仅有部分场次成功时，保留原件并处理阻断和冲突。提交后确认未完成时，重开原主库核对，再原样重送。先核对实际发生的两条替换，只有确实都执行过才同时保留。
3. 旧 1.3.0 JSON 保存了组级快照。若同一动作的口径混用，先核对预览中的每个原组与分离后的位置，再确认导入。分离按原组绑定原口径和原值，不默认换算。旧 1.3.0 CSV 没有逐组条件或争议标记，修订与删除需回原库核查。若原组散列与父项口径不符，改用配套 JSON 或完整数据库备份。缺失真实数值或时间时，散列无法还原原件。
4. 旧版单独的 `.legacy.json` 可按旧 JSON 入口核对。新 CSV 有配套旁件时应同时复制。主件与旁件分两次替换，若中途退出造成内容不匹配，先保留现有文件，再从源库重新导出到新路径。缺件时不能将部分文件当作完整备份。
5. 旧程序不认识新版交换协议。回退时保留新版完整库、离线队列与新记录，另用旧程序和升级前备份核对缺口。旧件按原签发编号重开。不可通过更改版本号绕过迁移与完整性校验。

合成回归可在项目根运行 `python -m pytest -q tests/training/test_exchange*.py`。实际硬件断电、手工伪造完整文件、来源已丢弃且未备份的内容均不在此证明范围内。
