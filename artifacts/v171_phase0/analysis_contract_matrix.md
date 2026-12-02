# 问题 2 与问题 3+5 接口审计

审计日期：2026-12-02。依据实际代码路径，未实现 `session_advice.py`。

|职责|已有服务/入口|可复用能力|必须提取的公共输入|新增编排职责|并发/冻结边界|缺口|
|---|---|---|---|---|---|---|
|动作级历史|`training/current.py:190`、`training/daily_history.py:91`|单动作 AdviceContext、同动作历史筛选、签发快照|instance_id、definition_version、equipment、load basis、sets、RIR/RPE、ROM、order、rest、completion、revision|在 session 层只捕获一次 cutoff 并传给每个动作|首个实际完成组前冻结输入和签发；之后保留自由记录|无 session-level orchestration；各动作独立调用可能有不同 cutoff|
|肌群级暴露|`training/catalog.schema.json`、`exercise_catalog_seed.json`、`anatomy.py`|display region、proposal 与 reviewed snapshot 的边界|direct/indirect/unknown、频率、最近直接刺激、质量/疼痛|仅在正式审核映射后聚合，不把 proposals 定量化|映射版本和可见时间需冻结|当前全部 46 动作 93 proposals 未审核，禁止计数|
|多动作表现|`workflows/multi_period.py`、`longitudinal.py`|各动作独立轨迹和周期事实|动作身份、协议条件、时间窗口|生成并列动作轨迹、共同进步/稳定/分化/下降/数据不足|不同动作不得共用负荷轴；报告读取 frozen run|缺少肌群级综合合同和动作特异误差|
|整场练前分析|`current_advice`、`daily_decisions.option/decisions`|逐动作建议和签发 signature|session、动作顺序、用户目标肌群、Outcome Domain、近期暴露、身体状态|新增纯编排层，复用逐动作服务，统一 cutoff、摘要、逐动作合法目标|首个实际组开始后禁止自动重算；并发版本校验|当前没有 session advice、统一冻结和多目标 Outcome Domain|
|报告|`report_objects.py`、`period_report.py`、`report_reading.py`、`review_page.py`|冻结 payload、source_run_id、分页详情|daily/weekly/monthly window、cutoff、历史可见性|重新计算或读取的边界必须显式|历史报告不可被新事实重写；UI 查询可分页|存在 UI/正文截断限制，需分页/筛选/搜索|

不可复制的业务逻辑包括签发、可比性判断、权限/拒答、状态机和数据库写入。后续实现必须调用现有服务，不能复制规则。
