# R4：旧摘要曲线的冻结日历缺周

最终语义复核发现：旧报告已有 `reading_ref` 时，力量摘要预览没有每条轨迹的 `periods`，但仍保存顶层冻结日历。默认摘要实际绘图仍为 `[10,10]`；同份完整旧报告进入全部轨迹后从完整冻结引用读取，才显示 `[10,null,10]`。仅保存部分内联轨迹的旧报告原先两个入口都连线。实际旧行为及读取种类见 `legacy-summary-baseline-observed.json`，没有把部分旧报告的全部轨迹路径误记为通过。

新增 `tests/integration/test_legacy_summary_calendar.py` 在未改产品时为 **4 failed / 3 passed**，失败均为真实页面的缺周线序列；基线保留于 `legacy-summary-before.txt/xml`。

仅修改 `ui/review_page.py::report_line_points` 及其实际渲染调用：原轨迹已有 `periods` 时保持其优先级；旧力量预览缺少该字段时，按冻结全局日历的 `[start,end)` 与本轨迹已保存的有效点日期补空周断点。不使用其他动作的完成量，不重算统计，不读取完整对象，不修改原报告存储或正文。当前部分日使用日历 `end`，不按 `observed_end` 的日期误排除当天已有点。身体缺日和来源估计点规则保留。

修后相关专项 **54 passed**（含新增7项），见 `legacy-summary-after.txt/xml`。新断言覆盖：旧完整引用／旧部分内联、默认打开与刷新无完整对象读取、摘要与全部轨迹均断开、实际标记仍仅两个、部分日边界、原轨迹周期优先、身体缺日和低频估计语义、旧原始载荷与正文逐字节不改。Ruff及该范围差异空白检查通过。

```bash
.venv/bin/python -m pytest tests/integration/test_legacy_summary_calendar.py -q
```

此次是同一R4缺周错误的旧阅读路径补修。完整仓库和四个最终浏览器由主验收在此补修后的统一源码上重跑，之前2849项通过结果保留为中间回归，不冒充此最终源码的结果。
