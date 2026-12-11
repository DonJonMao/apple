# 月报 v3 证据

本目录只包含合成训练、合成身体记录和已获准公开资料的验证工件。数据库、凭据、请求头和本机私人绝对路径不进入提交。各批次保留原身份和失败，当前不能据此宣布最终验收完成。

当前实现为已推送的 `a28e4cc`，完整软件回归 3629/3629 通过。当前 Prompt 2.7.0 的真实模型验收待追加预算授权；08 目标规模冷生成 41.452 秒仍超过 15 秒要求。历史成功不代替这两项未完成验收。

| 工件 | 身份与范围 |
| --- | --- |
| `baseline/month.md` | `499c2db` 评审时已保存的合成事实报告，逐字节复制，不重新生成。其结束时刻是上海时间 `2026-11-30T23:59:59+08:00`，结束不含，仍属未完整自然月。 |
| `baseline/receipt.json` | 原报告 ID、源文件逻辑身份、41,493 字节及 SHA-256；核对了 assessment 副本和原场景文件两处。 |
| `diagnostic-01/` | 本次实现早期、选择式生成链合并之前的三份真实模型诊断：M01、M08、M09。每份一次首答和一次修复，共六次真实出站调用，全部被发布校验拒绝。 |
| `baseline/handwritten-target.md` | 历史手写目标示例，原字节保留；不是产品或模型输出，其旧截止和建议不取代本轮合同。 |
| `diagnostic-02/`、`diagnostic-03/` | 选择式链路开发诊断。02 的 4 份软件发布均被助手语义审核判错；03 的 4 份最终语义通过（首答 2 份、修复后另 2 份）。保留原文及失败，不并入正式分母。 |
| `formal-01/`、`formal-02/` | 两轮完整矩阵的输入、首答、修复、冻结实际报告及合成夹具。最终语义通过分别15/18、17/18，错误发布均0。 |
| `formal-0*-semantic-review.*` | 独立助手语义审核身份、逐例失败和统计；并非真人或专业训练审核。 |
| `integrated-facts/` | 较早合并版本的真实事实生成，零模型调用；不能冒充最终源码结果。 |
| [`facts-final-05/`](facts-final-05/manifest.json) | `21ccc0b` 分析代码的 9 种实际事实报告，0 模型请求；216 条原组逐项核对。当前 `a28e4cc` 仅修复生成页布局与设置作用域，未改分析链；保留这些报告原生成时的源码身份。 |
| [`followup-prior-high-final-01/`](followup-prior-high-final-01/receipt.json) | 10 种实际后续更新，含持平仍低于旧原组、条件变化、修订和历史月；独立助手审核另存，不改原自动回执。 |
| [`pytest-full-03/`](pytest-full-03/summary.json) | 3624/3624 通过，收集、执行、结束节点恰好一次；src、tests、tools 和关键配置前后一致。01/02 的原失败批次分别保留。 |
| [`tested-code-21ccc0b.json`](tested-code-21ccc0b.json) | 测试快照与提交后的工作树、实现提交和已核对远端 SHA 的映射；不授予模型或科学有效性。 |
| [`pytest-full-04/`](pytest-full-04/summary.json)、[`tested-code-a28e4cc.json`](tested-code-a28e4cc.json) | 当前 `a28e4cc` 的 3629/3629 完整回归，收集、执行、结束节点恰好一次；源码、测试、工具与配置前后稳定。 |
| [`implementation-change-map.json`](implementation-change-map.json) | 原基线、合入上游、当前实现之间的逐文件变更列表，区分保留上游与本任务相对上游的差异。 |
| [`static-checks-03.json`](static-checks-03.json)、[`static-checks-04.json`](static-checks-04.json) | 当前产品静态检查及完整暂存检查：四份冻结历史失败日志含 9 处尾随空白，完整暂存检查失败；保留原字节，精确排除这四份后其余全部通过。额外根目录 lint 的历史片段失败另见 01。 |
| `browser-final04-*` | 两套各 10 页主矩阵及额外 20 页关键表实际 Arrow 数据检查。报告、UI 和后续修复的源码身份分别登记。 |
| [`ui-real-M01/`](ui-real-M01/failure-diagnosis.json) | 最后诊断因工具误用只读禁网包装失败，实际模型出站 0；事实版 1.417 秒可见。预算预留和失败保留，不计真实 schema 验证。 |
| [`controlled-formal-ui-summary.json`](controlled-formal-ui-summary.json) | Streamlit/Chromium 受控传输回放；输入、先行事实版和新版本、重开与下载核对。属于软件回归，0 真实模型请求。 |
| `performance-final03-*/` | `486851f` 的原个人月／周完整测量，以及新增部位规模31次生成超预算。新增规模重开因驱动等待错误未开始，详见其 `measurement-scope.json`。 |
| `performance-final07-*/` | 历史 `21ccc0b` 的三项完整测量；目标规模冷生成 42.105 秒失败，三个生成页有首屏布局失败，原记录保留。 |
| `performance-final08-*/` | 当前 `a28e4cc` 同输入复测，共 186 次交互及 186 次完整下载；生成／重开各六宽布局均通过，目标规模冷生成 41.452 秒仍失败，其他延迟指标通过。 |
| [`performance-final08-concurrency-disclosure.json`](performance-final08-concurrency-disclosure.json) | 08 个人月报开头约 40–42 秒与功能浏览器重叠，含冷阶段；影响未量化，样本未修正，不能称全程无其他 UI 负载。 |
| [`ui-generation-settings-layout-aggregate-01/`](ui-generation-settings-layout-aggregate-01/receipt.json) | 当前生成页九场景各六宽，54 个完成态视图通过；两部分同源汇总，原第一进程中断单列，不能冒充单次完整运行。 |
| [`report-settings-ui-candidate-review.json`](report-settings-ui-candidate-review.json) | 当时的原生计划选择、设置作用域和受控双版本审核；月份原生提交在该回执时点仍待验，后续补查独立保存。 |
| [`report-settings-native-month-final-01/`](report-settings-native-month-final-01/receipt.json) | 08 测量及审计后单独补查，真实原生日期组 11→10 月提交并签发通过；保留所选计划 9，旧任务退出，新旧报告与导出冻结，0 模型调用。 |
| `assembly-reuse-review-01.*`、`storage-window-review-01.*` | 分阶段 profile、等价复用和诊断 smoke 的边界。最新 38.575 秒 worker 冷生成仍超预算，不能把 2 次热 worker 值当浏览器 p95。 |
| [`privacy-review-02.json`](privacy-review-02.json) | 工具输出事件与该时点内容检查。一次环境检查实际输出了代理认证字段；未写入仓库，工具历史无法撤回，后续仅在内存中核对，未修改共享凭据。 |
| [`privacy-review-03.json`](privacy-review-03.json)、[`privacy-review-04.json`](privacy-review-04.json) | 新增工件及补充暂存检查后的最终工件、代码和性能元数据内存比对，内容无凭据匹配、无公开工件私人路径或禁止数据文件；不撤销上行已披露的工具输出事件。 |
| [`delivery-assessment.json`](delivery-assessment.json) | 13 项要求的实际状态与证据映射，明确当前模型验收和目标规模冷生成未完成；不是自动完成认证。 |
| `delivery-manifest.json` | 文件字节数、散列和逐项证据登记。登记不代替软件、模型语义或完成标准审核。 |

`diagnostic-01` 的三份诊断使用本机 DeepSeek V4 Flash、`json_schema:bounded` 和提示契约 1.5.0。配置以端点散列标识，保留预算、耗时、停止原因、使用量、拒绝原因和原始响应。它们消费本轮 12 份开发诊断预算中的 3 份；修复调用另外计数。这不是前次评审的六次模型请求，也不是最终合并版本的正式模型验收。

基线报告和 v3 新夹具的身份不同：v3 增加明确的计划会话、时间身份和身体对照输入，完整月截止也改为十二月一日零点。因此基线用于说明历史行为；不能将它与 v3 结果声称为严格相同输入的 A/B 测试。

历史工件由以下命令导出，已有文件内容不同时拒绝覆盖：

```bash
PYTHONPATH=src:. .venv/bin/python tools/monthly_report_v3_artifacts.py
```

清单登记已实际产生的事实、历史模型批次、浏览器、性能、回归和兼容证据，并保留未完成状态。只重建清单可运行：

```bash
PYTHONPATH=src:. .venv/bin/python tools/monthly_report_v3_artifacts.py --inventory-only
```

可通过 `--assessment <json>` 传入逐项状态与证据文件映射。状态仍是待核实的报告声明；程序检查文件是否存在并保存散列，不自动授予“语义正确”或“任务完成”。

后续批次使用 `--run-root <目录>` 导出。原响应和 Markdown 是逐字节原件；JSON 是明确脱敏投影，`export-receipt.json` 同时保留原 SHA 和导出 SHA。`report.json` 只导出报告身份，完整可读正文在 `month.md`，事实和引用在 `fixture.json`、`judgment.json` 及各次请求中。重复的大型内部对象不作为原 JSON 全量副本宣称。

性能／页面工件使用 `--measurement-root <目录>`；工作区、数据库、知识库、脚本及原始 trace/log 排除。原截图和 Markdown 保留字节，JSON 仍标为投影。每个源批次原验收状态不因导出而改变。

全量测试使用 `--pytest-root <目录>`；完整节点列表、分片分配和结果均保留，日志明确脱敏投影，原散列另记。失败批次不会因后续通过而覆盖。

可直接阅读核心前后：旧产品 [baseline/month.md](baseline/month.md)、当前事实版 [facts-final-05/M01-1/month.md](facts-final-05/M01-1/month.md)、历史真实模型版 [formal-02/M01-1/month.md](formal-02/M01-1/month.md)。当前 Prompt 2.7.0 尚未进行新的真实模型验收；历史 2.6.1 的成功不能当作它的结果。

同一当前事实链的对照为 [动作冲突 M04](facts-final-05/M04-1/month.md)、[顺序变化 M06](facts-final-05/M06-1/month.md)、[身体缺失 M07](facts-final-05/M07-1/month.md)、[静息心率共同变化 M08](facts-final-05/M08-1/month.md)、[相反观察 M09](facts-final-05/M09-1/month.md)。[预算账本投影](model-budget-review-01.json)记录原两轮和所有诊断预留；没有第三轮授权或出站。
