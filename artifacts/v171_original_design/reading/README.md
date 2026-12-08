# R1 与 R4 的冻结报告验收

基线使用 `7abdee8227a5fb1adce11e05fe6ebb803b749514`。夹具在隔离的合成 SQLite 与知识库中签发周报和月报。Chromium 以 1440 和 390 像素打开正式报告，下载的 UTF-8 字节与签发时保存的字节逐份比较。账表计数比较包含报告、分析运行、工作流运行和冻结对象。

## 复现与修复

- R1 的单侧记录在上海时间 2026-11-17 07:00 测得 81 kg，于 2026-11-23 00:00 截止。基线两份报告都冻结了体重来源修订，训练轨迹为空，关联等级为 `co_occurrence`。修复后有效训练覆盖为 0，关联等级和关系类型为空。来源修订与个人观测可以继续查阅。
- R4 的批准夹具在同一天两场训练记录 3 个合格工作父组，其中胸大肌的直接组为 2 个，来自 1 场和 1 个训练日。基线周报和月报的切片可读到这些值，概览和下载中没有目标肌群的组数。修复后概览、正文、精简投影和可追溯详情均来自同一份签发数据。
- 月报按原半开窗口分别统计工作组、场次和训练日。跨月分段在两个月各保留工作记录，定量肌群暴露按父组锚点归属一次。同日两场使用 2 场与 1 个训练日。未完月显示已观察日和同等已过日历长度内的比较值。
- 发现在冻结报告里按实际动作查找期内原组。三动作夹具记录相同次数、次数增加和次数减少各一条轨迹。未匹配同协议误差的轨迹保留描述性方向。正文保留两类睡眠反例及 RIR 条件。证据页按查阅时的来源权限核验冻结引用。

## 重跑

```bash
TMPDIR=/dev/shm PYTHONPATH=src:.:tools python tests/training/original_design_summary_browser.py \
  --output /dev/shm/original-design-reading-candidate.json
```

在基线检出中设相同 `PYTHONPATH`，运行修复后检出的脚本，传入 `--app-root` 指向基线检出及 `--baseline`。安装 Chromium 的 Playwright 运行环境后，两种模式均从仓库的 `app.py` 打开已有签发报告。

- `test_body_only_week_and_month_keep_observation_without_relationship_and_survive_late_revision` 通过晚到体重修订对比两份旧报告的字节与新签报告。
- `test_training_only_and_unqualified_same_window_never_get_relationship_evidence`、`test_night_spo2_stays_a_preserved_timepoint` 与 `test_repeated_sleep_comparisons_keep_both_counterexamples_and_require_one_stream` 覆盖不同侧的缺失、睡眠区间内的单测量值和协议拆分。适用的体重与训练、身体成分与已审核暴露允许同窗并列。
- `test_phase4_b1_hand_counts_use_half_open_calendar_and_exact_frozen_ids` 与 `test_month_reading_uses_one_parent_anchor_for_segments_crossing_month_boundary` 核对手算数值、历史月份及来源相同的投影。
