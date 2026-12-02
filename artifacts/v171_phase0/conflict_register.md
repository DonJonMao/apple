# Phase 0 冲突登记

审计日期：2026-12-02。以下均按“已观察证据 / 待确认风险”区分，未把未证实风险写成 bug。

|编号|实际文件/位置|现状与证据|风险|v1.7.1要求|建议阶段|阻塞|
|---|---|---|---|---|---|---|
|C01|`exercise_catalog_seed.json` policy、`anatomy.py`|display_regions 是导航分类，93 proposals 全部 unreviewed|导航/上游标签被用于定量训练量|只允许 reviewed_anatomy 承担定量|Phase 1|是|
|C02|same|direct/indirect/unknown 尚无正式审核映射|暴露统计不可审计|保留原始事实和未知|Phase 1|是|
|C03|M11/M12 evidence matrix|Pelland fractional 0.5 是群体模型；Swinton average sets/session 是研究层变量|被误读为个人权重或每周肌群剂量|两个 DOI 独立，禁止个人折算|Phase 1/2|是|
|C04|M12 scope|五种表现结局，不含肌肥大|用于肌肥大或恢复因果|Outcome Domain 受限使用|Phase 1|是|
|C05|`docs/*` reliability references|Hopkins/Grgic 主要是可靠性方法与 1RM 条件|ICC 被当作微小变化可信，误推普通工作组/RIR/器械|动作/协议特异误差，否则输出数据不足|Phase 2|是|
|C06|`training/current.py:190`|当前建议以单 instance 捕获 cutoff|整场多动作可能不同 cutoff|session 编排只捕获一次 cutoff|Phase 3|是|
|C07|`ui/review_page.py:120`, period/report caps|UI/正文有 30、12、3 等显示限制|完整轨迹不可见但存储仍在|分页、筛选、搜索，不能只删限制|Phase 4|否|
|C08|Outcome audit|training_goal 只有粗粒度 profile，未分离 Muscle Target/Outcome Domain|肌肥大、最大力量、功率混用|显式目标、历史版本、科学绑定|Phase 1/3|是|
|C09|health analytics|睡眠/RHR/HRV 是观测事实|观察性关联被写成因果或公斤调整|保留共同出现/个人关联/干预证据层级|Phase 2|是|
|C10|rights matrix|部分 PDF、M12 第三方/OSM 权利未完全核验|未授权资料进入生产用途|许可 unresolved 时拒绝生产批准|Phase 0/1|是|
