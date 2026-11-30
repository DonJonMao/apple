# 周月报告正文定向修复

审查基准为发布提交 `3d57a70cfe3cbed23902a2d0046810c0a680c0c9`，其受验源码为 `e884f1fc352cbda185859e44d4cff90c240c8e14`。本轮最终受验代码为本地提交 `095e23ef54f9457190ec5ca9310b556171b7ba88`，未推送或部署；8501 服务未重启。`90de32e` 是本轮保留的 4.1 中间版本，不混用其性能样本。以下只使用隔离合成记录和本轮公共资料备份，无远程模型调用，不代表人体效度或实体手机验证。

可直接阅读同批记录的新[周报](../artifacts/product_repair_20261130/report-product/after/week.md)、[月报](../artifacts/product_repair_20261130/report-product/after/month.md)和[夹胸联合观察](../artifacts/product_repair_20261130/report-product/after/clue.md)。修前对应[周报](../artifacts/product_repair_20261130/report-product/before/week.md)、[月报](../artifacts/product_repair_20261130/report-product/before/month.md)、[夹胸报告](../artifacts/product_repair_20261130/report-product/before/clue.md)，由只读基线源码生成；修后继续使用同一合成数据库，旧报告逐字重开。各次显式生成另有报告身份，不把事实快照ID不同当成正文改写。[修后回执](../artifacts/product_repair_20261130/report-product/after/receipt.json)记录版本、关注事实、来源和完整日覆盖。

最终正文使用 `joint-period-report-4.2.0`，阅读投影为 `report-reading-view-4`，完整多期算法仍为 `calendar-multi-period-1.1`；报告版本参与生成缓存身份。4.1 的既有样例原字节保存于 [after-reading3](../artifacts/product_repair_20261130/report-product/after-reading3/receipt.json)，未覆盖其历史唯一文件。旧冻结正文按原身份、原字符串读取。

非估计身体曲线直接读取已冻结的完整日、部分日 `daily_points`；不重新统计，也不把同日高频原样本全部传到首屏。每点保留日期、原日值、样本/片段数、完整标记及冻结事实身份；样本/片段数不代表独立测量次数。点选按同一轨迹与日期打开当日全部原值、时间、原引用和 observations/睡眠事件，不能把日索引当成原样本索引。估计仍逐个保留实际发布点及支持窗口；力量仍保留全部实际场次点。旧 reading-view-3 继续使用原来的原点索引和原冻结投影，旧正文及完整事实不改。两个版本的实际读取器通过只读 SQLite 交叉读取同一批 4.0、4.1 旧报告，完整对象、阅读投影及 Markdown 哈希全部一致；最终 4.2 完整多期事实与原 4.1 完全相等，见[旧冻结与完整事实等价](../artifacts/product_repair_20261130/report-product/reading4-legacy-freezes-equivalence.json)。

实际百万月报的[只读尺寸诊断](../artifacts/product_repair_20261130/report-product/daily-projection-million-month-size.json)使用同一冻结对象：阅读 JSON 从 47,406,671 降到 1,953,265 字节（减少 95.88%），普通心率从 236,640 原点改为 173 个既有日点，样本/片段数仍为 236,640；全部原点及引用仍在完整事实与审计对象。该成绩是同一真实合成冻结对象的投影尺寸，不是新冷生成或最终页面延迟成绩。4.2 的[47 项组合检查](../artifacts/product_repair_20261130/report-product/daily-projection-tests-r2.txt)与[真实身体日点烟测](../artifacts/product_repair_20261130/report-product/daily-body-browser-smoke-r2/browser.json)已通过，最终受验浏览器还独立重跑相同反例。全量和性能复验由总交付分别列示。

首屏先按动作、物理条件、负荷口径归纳一致变化，再给一条可核对的代表原组。首组增加、末组减少时明确写出分化，不合成整体力量分数。完整轨迹、各组负荷、实际次数与 RIR、日期、原组引用和比较覆盖仍在逐组展开、图点和完整审计中。各期覆盖表可展开，避免生成页面的首条实际发现被重复组位与八行覆盖推下首屏。月报仍以真实场次和日值统计，不从周摘要再次求月值。

本期没有可比原组时，上一期发生的首次下降按最近实际日期描述，不写成本期首次。月内场次代表值和最新一场原组的次数、RIR 分开说明；最新不可唯一配对的点不进入代表组努力记录。关注项同分时按稳定轨迹身份和原组引用选择，不用显示名称或可能受显示字段影响的摘要哈希排序。

联合观察保留所有独立原组事实，只有同动作、同条件、同一批实际相邻场次且变化模式相同的组位才合并展示。三个组位对应同一场时，场次数仍为一。正文列支持日期、反例日期、RIR 缺项与已填边界；原始明细保留全部配对、原组引用、当前可辨认的先前动作范围。此前工作组按该组开始前全场已完成的工作组计数，包含本动作较早组，不凭名称猜测“推举组”。同日、实际练前和练前已知分别保留。

四场夹胸记录有三对相邻场次，两对在此前工作组更多时次数降低，另一对组数更多但次数未降。关注项由这条联合事实选择，携带同一 `fact_id`、原场次和原组引用；页面“核对这条发现的原场次”打开该报告冻结的记录。动作改名、排列变化和加入无关动作不再由名称排序选走关注项；没有明确联合线索时保留可核对的原训练或覆盖缺口，不创建任务。

RIR 的精确 0、精确 2、下界 ≥4 与未填分别保留。下界不再显示为“未填”，也不计入真实缺项；范围比较复用既有边界差实现，在不能求精确差时写明“无法精确比较”。原组卡片和下载使用相同显示含义。训练复制仍须清空这些实际值，特殊组复制另见对应交付。

资料展示不再按 W 编号把整组引用塞入身体章节。已审核且适用的具体方法绑定当前真实训练、RHR、SDNN 或睡眠事实，并冻结 `reading_evidence_bindings`。静息心率段落不再附“加重量还是加次数”；缺少睡眠或 SDNN 时仍保留 RHR、力量轨迹、未匹配场次数和实际关注项。一般 HRV、睡眠及未能对应当前事实的方法保留在按问题读取的二级依据；完整证据、限制、冲突、撤销和检索未命中原因均可读取及审计下载，不按固定条数丢弃。

身体摘要及表格使用相同的完整日分母：两天参与比较、另一天是部分日时直接分开列出；比较范围显示完整截止时刻。夜间与没有匹配到记录睡眠区间的序列明确区分，后者不代表已确认清醒。报告身体图点读取同一冻结 series 的 observations、原始引用、时间、实际 sleep episode 身份及来源冲突，后续源修订不会替换此处记录。身体入口的详细修前修后证据见[夜间条件及覆盖](../artifacts/product_repair_20261130/body-conditions/after-r4.json)。

本轮定向阅读 [12 项软件回归](../artifacts/product_repair_20261130/report-product/final-reading-r6.txt)覆盖合并/分化、场次数、四态 RIR、真实日期、月内代表值与最新实际分开、同分关注稳定身份及单位换算。开发中的 [69 项组合回归](../artifacts/product_repair_20261130/report-product/tests-r6.txt)另保留真实 Repository、冻结重开、审计重建、旧报告不变和来源当前权限，不能再加到最终全量分母。最终全量回归见本轮总交付。早期浏览器环境与驱动失败保留在[尝试记录](../artifacts/product_repair_20261130/report-product/attempt-history.md)，没有计为成功。

最终 [七场景浏览器回执](../artifacts/product_repair_20261130/report-product/browser-reading4-final/browser.json)全部通过：周报、月报、夹胸关注原场次、五期 13 后首次 12 的平台反例、夜间 12/区间外 20 与完整/部分日、无检索结果、实际睡眠/SDNN 可比配对。每例均从正常页面生成、保存、历史重开，并逐字核对两次 Markdown 下载。身体曲线独立核对三条冻结日值，实际点中 11 月 16 日后显示两条原 12 次/分、各自原引用、时间与睡眠引用；后来修订一条为 999，历史重开仍为两条 12。未知完整标记不当作部分日，来源估计不当作完整日独立测量，sleep episodes 不误写为零事件。390 宽月报首条实际发现完整可读。

最终 [RIR 正常录入回执](../artifacts/product_repair_20261130/report-product/rir-browser-reading4-final/browser.json)通过两场共八次真实训练页面保存：精确 0、精确 2、≥4，以及把已填 1 清空保存为真缺失。新报告、点入原组卡和下载均保留四态；修改前已冻结报告逐字不变。

两套最终浏览器均在 `final-095e23e` 快照运行、正常退出，`complete=true` 且 `source_unchanged=true`。各自观察的 177 个 Python/入口文件逐项匹配受验清单；全部 586 个产品/测试/工具/资源文件在快照与当前工作区均匹配该提交的清单，见[最终源码等价回执](../artifacts/product_repair_20261130/report-product/reading4-final-source-equivalence.json)。源有漂移的早期回执不作为最终验收。

功能验收的单次下载通过，不等于连续 31 次压力下载稳定。90 中间轮曾出现 Chromium 取消；默认按钮与隔离 wrapper 的 `on_click='ignore'` 对照均出现过失败，没有据此修改生产按钮，也不能认定唯一底层原因。最终 C 压力已明确使用计时外 1100ms 操作间隔，保留每页 1 冷＋30 热下载，取消不自动重试或跳过；生成、重开预算不变。

C 的 personal 周档首次运行在第五次生成操作后显示任务失败/过期，等待新报告身份超时，只有四个有效样本。原 Future 具体异常未持久保存；另开同参数、共享资料根的 31 次有界生成诊断全部 ready，未复现异常，不能据此确认根因或宣称已修。原失败保留，另按相同 C 源码与原参数开展独立完整复测，不拼接原四个样本，见[诊断方法与边界](../artifacts/product_repair_20261130/performance/browser-reading4/personal-job-diagnostic/method.md)。诊断、原失败及最终正式压力结果见[浏览器性能交付](product_repair_browser_performance.md)。实际性能分格、实体设备和部署状态以本轮总交付各自的证据为准。
