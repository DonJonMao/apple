# HealthZIP 4.26 网页审核入口

[4.25 基线 c4c7bd43](https://github.com/DonJonMao/apple/tree/c4c7bd432bb116e2176d8a3379d300439ee59a94) · [4.26 产品与测试 0320ae88](https://github.com/DonJonMao/apple/commit/0320ae883622fa7d68a55e11034f69f0ac0a1dda) · [产品和测试差异](https://github.com/DonJonMao/apple/compare/c4c7bd432bb116e2176d8a3379d300439ee59a94...0320ae883622fa7d68a55e11034f69f0ac0a1dda) · [验收提交 1dcf8dcd](https://github.com/DonJonMao/apple/commit/1dcf8dcd5ce86f339b1e7109cfa49a80849791c6)

## 给独立审核者

请先读[逐项问题与反例](../decision_426/issues.csv)，在上述产品差异中追踪展示、判断、实际写入和读回，再与[验收报告](../decision_426/README.md)对照。优先核查无时点的不适跳过是否仍会放行进阶，以及结束后手机、电脑和备份是否指向同一条确认实绩。为每个问题另构造一个邻近输入和正常对照。报告严重程度、文件与行号、最短复现、预期、实测及退化风险。区分实际执行、静态推断和未验证项。仅用隔离合成数据，不调用真实模型或生产服务。

以下链接可在 GitHub 直接阅读，在线审查无需解压。

| 问题 | 代码与可执行测试 | 原始证据 |
| --- | --- | --- |
| R01、R03 不适跳过和侧别 | [限制判断](../../src/healthzip/training/daily_decisions.py) · [采纳复核](../../src/healthzip/training/review_option.py) · [回归](../../tests/integration/test_workbench_restrictions_426.py) | [旧事务](../decision_426/training/before/transactions.json) · [新事务](../decision_426/training/after/transactions.json) · [双侧回执](../decision_426/training/after/side_receipts.json) |
| R02 离线结束 | [记录页](../../src/healthzip/ui/offline_recorder.html) · [浏览器](../../tests/training/offline_finish_browser_check.py) · [接收端](../../tests/training/test_offline_finish.py) | [旧回执](../decision_426/offline/before/synced/receipt.json) · [确认](../decision_426/offline/after/synced/receipt.json) · [放弃](../decision_426/offline/after/discard/receipt.json) · [冲突](../decision_426/offline/after/conflict/receipt.json) |
| R04、R09、R10 同场运动、体重和活动能量 | [测量修订](../../src/healthzip/db/apple_measurements.py) · [体重历史](../../src/healthzip/db/apple_history.py) · [回归](../../tests/integration/test_apple_measurement_review_426.py) | [两版服务结果](../decision_426/apple/replay.json) · [手机操作](../decision_426/apple/after390/steps.json) · [升级与回滚](../decision_426/apple/upgrade.json) |
| R06、R07 组时序和次组中止 | [动作进展](../../src/healthzip/ui/sequence_review.py) · [工作组事实](../../src/healthzip/analytics/work_set_reading.py) · [回归](../../tests/integration/test_progress_slots_426.py) | [交错场次](../decision_426/training/after/cross-390/proof.json) · [次组原件](../decision_426/training/after/stopped-390/original.png) |
| R05、R08、R11 周月报方向、转折和跟进 | [可比方向](../../src/healthzip/workflows/observation_prose.py) · [月内重点](../../src/healthzip/workflows/report_highlights.py) · [回归](../../tests/integration/test_monthly_decisions_426.py) | [合成输入](../decision_426/periods/inputs/) · [先签周报的旧月报](../decision_426/periods/before/incline_prior/month.md) · [新月报](../decision_426/periods/after/incline_prior/month.md) · [历史重开](../decision_426/periods/history.json) |

[最终回归与早期失败](../decision_426/verification.json) · [983 项受测文件摘要](../decision_426/source.json) · [重放的修后断言](../decision_426/check_replay.py) · [个人规模](../decision_426/timing/personal.json) · [重点组规模](../decision_426/timing/targets.json)

## 下载与复核

- [4.26 完整离线交付包](HealthZIP_4.26_0320ae88.zip) · [SHA-256](HealthZIP_4.26_0320ae88.zip.sha256)。解压后打开根目录的 index.html。内含 758 份验收文件、28 个改动的产品文件、6 个新增测试文件、根说明、入口及从 c4c7bd43 到 0320ae88 的补丁。可查看 291 份原文和 162 张截图。完整项目依赖和未修改源码可从仓库获取。
- [4.25 合成测试依赖包](HealthZIP_425_Synthetic_Replay.zip) · [SHA-256](HealthZIP_425_Synthetic_Replay.zip.sha256)。可直接作为[总重放](../decision_426/replay.sh)和[训练重放](../decision_426/training/replay.sh)的 KIT。保留原复现包中的 21 个脚本和旧版断言实际读取的 23 份合成证据，逐字节核对，SHA256SUMS 只列这些文件。原任务书、重复截图及其他原始附件未随此包上传。confirm_425.py 仅验证修前现象。

在当前分支的完整隔离检出中激活项目开发环境，设置 CHROME 为本机 Chromium 的绝对路径。从仓库根目录运行以下命令。完整重放另需独立的旧版检出，命令使用本地 Git 新建于临时目录。

```bash
B="$PWD/artifacts/decision_426_bundle"
RUN="$(mktemp -d)"
(cd "$B" && sha256sum -c *.zip.sha256)
python -m zipfile -e "$B/HealthZIP_4.26_0320ae88.zip" "$RUN/release"
python -B "$RUN/release/artifacts/decision_426/verify.py" --source "$PWD" --browser
python -m zipfile -e "$B/HealthZIP_425_Synthetic_Replay.zip" "$RUN/kit"
(cd "$RUN/kit" && sha256sum -c SHA256SUMS && python -B confirm_425.py)
git clone --local --no-checkout "$PWD" "$RUN/base"
git -C "$RUN/base" checkout --detach c4c7bd432bb116e2176d8a3379d300439ee59a94
bash artifacts/decision_426/replay.sh "$RUN/base" "$RUN/kit" "$RUN/replay"
```

[全部专项与回归步骤](../decision_426/README.md)包含浏览器、迁移、性能、失败记录及未验证范围。不同合成库会生成不同 UUID，请在各自库内核对修订和下载字节。
