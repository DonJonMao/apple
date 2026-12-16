# HealthZIP 4.25 独立审核入口

仓库 [DonJonMao/apple](https://github.com/DonJonMao/apple/tree/feat/healthzip-monthly-v3) · 分支 `feat/healthzip-monthly-v3` · 受测产品 [d11055cf](https://github.com/DonJonMao/apple/tree/d11055cf8e9ab535f8d50603b8c309395386009b)

网页审核可直接打开下方源码、测试和原始回执。离线浏览请下载 [完整验收 ZIP](HealthZIP_4.25_d11055cf.zip)，解压到空目录并打开 `index.html`。

## 给审核者

请独立审查 4.25 的九项用户行为，优先检查离线实绩是否丢失、训练限制是否被错误解除。先看实现和反例，再核对验收结论。对每项发现给出严重程度、文件与行号、最小复现、预期和实际结果。区分实际运行、静态推断和未验证项。若只能阅读网页，请明确说明这一限制。

| 审核范围 | GitHub |
| --- | --- |
| 4.24 原始基线 | [产品 84bdad4a](https://github.com/DonJonMao/apple/commit/84bdad4a4d97d07aca70a2cda17c9a637ca4afa9) · [交付 cda61244](https://github.com/DonJonMao/apple/commit/cda61244d4f7d25e2f314a8f695114c76c67a8f2) |
| 4.25 原候选 | [f5fbbbb8](https://github.com/DonJonMao/apple/commit/f5fbbbb8082c7ec960603d179de8d850c590329f) · [从 4.24 到候选的差异](https://github.com/DonJonMao/apple/compare/cda61244d4f7d25e2f314a8f695114c76c67a8f2...f5fbbbb8082c7ec960603d179de8d850c590329f) |
| 4.25 修正产品 | [候选到修正版的差异](https://github.com/DonJonMao/apple/compare/f5fbbbb8082c7ec960603d179de8d850c590329f...d11055cf8e9ab535f8d50603b8c309395386009b) · [4.24 到修正版的全部产品和测试差异](https://github.com/DonJonMao/apple/compare/cda61244d4f7d25e2f314a8f695114c76c67a8f2...d11055cf8e9ab535f8d50603b8c309395386009b) |
| 独立验收 | [3de3703f](https://github.com/DonJonMao/apple/commit/3de3703fe23758ffa83b0ff742a1ca5e7626cd50) · [逐项三版对照与正常样本](../decision_425/issues.csv) · [验收报告与复跑命令](../decision_425/README.md) |

## 按问题查证

| 用户操作 | 实现与可执行测试 | 合成数据与回执 |
| --- | --- | --- |
| 01 离线双页接续、在途回执、存储失败 | [记录页](../../src/healthzip/ui/offline_recorder.html) · [常规移交](../../tests/training/offline_handoff_browser_check.py) · [异常及并发](../../tests/training/offline_integrity_browser_check.py) | [重放说明](../decision_425/offline/README.md) · [第二组写入](../decision_425/offline/after/second/receipt.json) |
| 02 热身中止与进阶限制 | [历史判定](../../src/healthzip/training/daily_history.py) · [异条件复核](../../tests/integration/test_history_reassessment_425.py) | [复核依据](../decision_425/training/recheck/README.md) · [服务结果](../decision_425/training/after/cases.json) |
| 03–04 运动能量订正与 XML 重排 | [导入](../../src/healthzip/importers/apple_xml.py) · [入库](../../src/healthzip/db/apple_workouts.py) · [修订可见性](../../tests/integration/test_apple_revision_visibility_425.py) | [迁移和重放说明](../decision_425/apple/README.md) · [导入矩阵](../decision_425/apple/final/matrix.json) |
| 05–06 末次并列、条件断点与返回最近完成 | [跨期比较](../../src/healthzip/workflows/multi_period.py) · [动作进展](../../tests/integration/test_exercise_progress_425.py) | [换重后并列](../decision_425/periods/final/tieload/month-390/result.json) · [条件缺失](../decision_425/periods/final/missing/month.json) |
| 07–08 密集月报与换序 | [重点判断](../../src/healthzip/workflows/report_highlights.py) · [报告测试](../../tests/integration/test_independent_reports_425.py) | [月报原文](../decision_425/periods/final/incline/month.md) · [首屏截图](../decision_425/periods/final/incline/month-390/first.png) · [二次换序](../decision_425/periods/final/again/month-390/result.json) · [周月报重放](../decision_425/periods/README.md) |
| 09 换侧后重新确认与采纳 | [训练工作台](../../src/healthzip/ui/strength_component/workbench.js) · [服务端复核](../../tests/integration/test_training_recheck_425.py) | [训练验收](../decision_425/training/acceptance.md) · [计划、实绩与草稿](../decision_425/training/after/side/proof.json) |

[测试结果与首次失败](../decision_425/verification.json)记录各轮分母。[源码清单](../decision_425/source.json)可用于核对受测版本。[离线页面检查](../decision_425/comparison.json)覆盖三种视口。合成测试与受控许可只验证程序行为，未验证真实模型、真人训练效果、实体 iPhone、Safari 或生产环境。

## 离线包校验

ZIP 包含 [1,622 份验收材料](../decision_425/)和 `f5fbbbb8-to-d11055cf.patch`。补丁从候选版本开始，已包含在修正版提交中。需要完整源码时请使用上面的受测产品链接。下载 ZIP 和 [SHA-256 文件](HealthZIP_4.25_d11055cf.zip.sha256)到同一目录后执行以下命令。

```bash
sha256sum -c HealthZIP_4.25_d11055cf.zip.sha256
```
