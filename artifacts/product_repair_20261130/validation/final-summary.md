# 最终 4.2 回归与正常入口验收

受验源码为本地提交 `095e23ef54f9457190ec5ca9310b556171b7ba88`，报告 `joint-period-report-4.2.0`、阅读投影 `report-reading-view-4`。未推送、部署或重启原 8501 服务。

| 本轮实际重跑 | 结果与范围 | 原始回执 |
| --- | --- | --- |
| 全量 pytest | 实际收集、执行均为 **2,737**，全部通过；失败、错误、跳过均为 0。197 个文件各分配一次到 4 个独立源码副本；仅用历史耗时平衡分配，不筛选测试。 | [结果](full-reading4/results.json)、[收集清单](full-reading4/discovery.txt)、[控制器](run_full_reading4.py) |
| 源码与测试输入稳定 | 586 个源码/测试/工具/资源文件、293 个额外静态测试输入，运行前后逐项 SHA 校验；四份副本和权威工作区无变化，没有复制 `.local`。 | [固定清单](reading4/source-freeze.json)、[实际结果](full-reading4/results.json) |
| Ruff | 通过。 | [原始输出](ruff-reading4-final.txt) |
| JavaScript | 工作台语法检查通过；日历/选择器 6 项通过，0 失败/跳过。 | [原始输出](js-reading4-final.txt) |
| 正常报告浏览器 | 周报、月报、夹胸关注、平台期、睡眠区间与部分日、无检索结果、睡眠/SDNN 配对共 7 场景全部通过；正常生成、保存、重开、下载、实际图点及冻结原记录。 | [浏览器回执](../report-product/browser-reading4-final/browser.json) |
| RIR 正常保存 | 两场共 8 次正常页面保存，覆盖准确 0、2、下界 ≥4、真缺失；新报告、原组卡和下载保留四态，旧报告字节不变。 | [浏览器回执](../report-product/rir-browser-reading4-final/browser.json) |
| 独立轨迹报告 | 同批库生成 14 份周月报，覆盖同值、首次下降、单次抬升后持平、严格下降、分步下降、波动和缺期；力量与同形 RHR 的分类、措辞、单位、保存重开与旧冻结一致。 | [14 份实际结论](../trajectory/after-reading4/comparison.md)、[完整回执](../trajectory/after-reading4/receipt.json) |
| 正常身体详情浏览器 | 从最终 C 快照复验正常夜间入口，实际 12/20 序列、原采样及睡眠引用一致；另实际点选 8 小时睡眠事件，正确读取 source_record_ids/episode_id；缩放滚动后选择保留，586 文件前后精确。 | [最终 C 回执](../body-conditions/detail-browser-reading4-final/receipt.json) |
| 正式六档性能完整性 | 后端 18 个 worker 正常退出；浏览器六档各 1 冷＋30 热生成/重开及每页实际 31 次下载完整。六档热生成/热重开达标，四档压力冷生成在两层均未达 15 秒；个人周档原失败及独立完整 r2 明确分开。 | [后端表](../../../docs/product_repair_backend_performance.md)、[浏览器表](../performance/browser-reading4/browser-final-summary.md) |
| AI 直接目视 | 查看最终版 10 张实际截图，并逐张记录可见内容与范围；不把滚动到其他字段的截图当作 RIR 值证明。 | [本次记录](root-visual-review-reading4.json) |

每个分片的完整日志和 JUnit XML 在 `full-reading4/`。四片实际用时约 211–220 秒，共享宿主上与浏览器和后端测量并行；分片时间不能相加成用户操作时延。

旧尝试继续保留：`full-final/` 为 2,722 通过、4 失败；其中三项暴露快照遗漏已跟踪的合成 ZIP/CSV 输入，一项是已经改变的关注措辞断言。补齐全部 293 个静态输入后，措辞断言改为同时验证语义和冻结身体关注的事实身份，`full-final-r2/` 在中间提交 `f137a60` 为 2,726 全通过。本次最终 4.2 另起四份副本完整重跑 2,737 项，没有拼接或累加旧成绩。

专项测试与全量回归有重叠，不相加为总分母。特殊组复制、正常身体详情及普通复制的真实浏览器回执分别见对应专项文档；其服务/组件代码与最终受验清单匹配。正确性通过不等于速度达标，正式六档性能另列。以上为隔离合成数据的软件验证与桌面 Chromium/AI 目视；未验证实体 iPhone、Safari、人体效度、个人预测或处方效果。
