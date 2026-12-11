# 报告内整场复制：只读方案 01

结论：可先做 `_historical_goal` 的私有只读借用；日历路径可在同批复用已准备 session，但必须保留它当前的独立输出，并携带原参数与实时修订 witness。不能给所有 session_as_of 消费者统一取消复制。

## 现有证据

仅阅读 profile04 和当前源码，没有运行测试、产品、模型、新 profile 或基准。profile04 为 11da35267e6f233fdbb2b671d318d65581428df9，源码 2c84afd6bc05378385055fa0ed7b403220ac244a95d1c963777a31ea35723db2；39.381秒含仪器开销。已有worker03的26.639秒属于独立实际诊断，不能用本方案预减任何时间。

- session_as_of：1842次、1.963877006仪器秒。
- 其中1642次最终 isolated_copy 合计1.737907278秒。
- historical_session：1124次，整条调用分支0.965294016秒。
- 日历 _session_fact 的直接session调用359次、0.499770267秒；binding_as_of再次调用359次、0.498812723秒。
- 前两处候选分支合计上限1.464106739秒，包含必须保留的重建与判断，不是净收益；不能再加整场复制总量或祖先时间。剩余日历 owned copy应保留。

## A：目标读取可窄做

`session_as_of(..., _share_report_readonly=False)` 保持公共默认完全不变。仅显式私有flag、当前report_event_reads与同repo匹配且无活动事务时，省去末尾整场isolated_copy。仍逐次按原用户、cutoff、include_deleted、原事件顺序和替换／删除语义重建；不合并不同cutoff，也不改变异常。

只让 training_performance 的 `_goal_replay.historical_session` 以及 `_historical_goal` 直接service fallback使用。外部传入historical_sessions callable的签名不变；不扩展到候选签发、review_binding历史依赖重放或所有公共调用。

本次无需新增session快照缓存。可借用当前调用从已有请求内exact-row事件缓存重建的结果；现有goal_cache保持精确(session_id,when.isoformat())键和单次performance生命周期。活动事务／savepoint保留原独立复制，SQL查询和回滚失效沿用现逻辑，避免引入新跨回滚snapshot状态。

实际下游安全点：

- session_plan_goals返回浅覆盖，内部selection/target列表确实仍是原plan引用，但这两个消费者只读取，不修改也不返回覆盖对象。
- _selection调用validate_outcome_selection，重新构造只含已校验标量的selection；_historical_goal的result.update不外泄原planned字典。
- resolve_review_goals通过validate_plan_goals重建outcome_options列表及selection字典；status/scope为标量，reason_codes为新列表。
- target_ids、possible_target_ids由新列表推导生成；_planned_exercises只返回新集合中的exercise ID。
- performance不返回goal_cache或历史session，返回的goal_bindings/_point.goal来自上述独立DTO。因此此处无需复制整场，目标片段本身已独立构建。

## B：日历不可直接取消复制，但可复用已拥有的session

当前_session_fact返回actions.condition、definition.display_regions、每组planned目标的原引用；notes/name也可能是异常旧版可变值。若让此处直接借用event-cache图后照原样返回，会破坏公开输出隔离，应否决这种做法。

窄方案让_session_fact保留现在的一次默认owned session，再将该对象送入binding的私有prepared路径。binding仍构造原user服务并执行svc._session所有权查询，随后原_binding、closing receipt、legacy事件边界、_issued_at、review-binding.evaluate及依赖资格全部照常执行，只省第二次同参数整场重建。

prepared envelope仅保留本地session及实际_events强引用、repo/connection、binding user、canonical session ID、精确timestamp(cutoff)和修订witness；构建前后取原data_version/PRAGMA data_version/total_changes，复用前再次一致才接受。无匹配scope、有事务、用户／ID／cutoff／events对象不符、修订变化或缺字段时走原session_as_of。不要将此元数据写入报告。

当前binding默认user_id=local；不能为配合传入service而悄悄改成service.user_id。不同用户的prepared session必须失败或回退。日历截止session也不能拿去替代review签发时刻、actual boundary或各历史goal时刻的session；这些仍分别重建。

只有ID和snapshot_cutoff的裸字典不够证明它是刚才那次合法重建。若小型witness使实现变复杂，应只做A，推迟B，不能省去可见性／所有权。若未来还要借用日历session，必须完整隔离最终投影中所有可变字段；那是更大的投影设计，本批不建议。

## 验证边界

本文件不是测试通过回执。实施后需完整旧新performance/goal_bindings/hash对照，目标列表及日历condition/settings/display_regions/plan/notes的返回修改隔离，精确不同cutoff、未来可见计划、过期／多目标／未知、foreign owner、删除替换、事务与savepoint回滚、外部提交、嵌套scope，以及prepared binding当前/legacy/early-late/错误witness回退对照。完整multi/Markdown/audit等价仍须复核后才讨论实际worker收益。

未涉及知识权限缓存，也没有新增模型授权或调用。
