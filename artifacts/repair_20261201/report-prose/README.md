# R5：普通报告逐组阅读和内部元数据

基线 `f45c96d325a7449136261a54ee5f9dc1b4dec475`；合成数据通过真实 `TrainingService` 事件写入，未使用私人健康库或用户 PDF。

| 用户操作／数据 | 预期结果 | 旧版实际结果 | 修复位置 | 新版证据 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 正常后台生成周／月报告；上斜史密斯单边 30 kg，原三组 9/9/8→10/9/8；RIR 2/1/未填；展开各组并下载 | 一个动作标题、一张按原组位的表、总结只有第 1 组多 1 次；全部 6 原组、日期、RIR 保留。不同器械／口径／未知条件分开，同日第二场和同场重复实例可区分 | 周／月均生成 3 个动作标题、3 张表；普通正文打印事实哈希及报告／算法／快照身份。基线 4 个针对性失败，旧冻结字节正确性 1 个通过 | `workflows/period_report.py::_series_lines/_strength_series_lines/render_report/render_question_report`；`workflows/report_reading.py::strength_groups/strength_findings`；完整多期对象的 `reading_strength_groups` 保留句子→各序列／组位映射 | `baseline.txt/xml`；原相关回归 `targeted-final.txt/xml`：80 passed；修正生产／冻结身份的 `producer-identity.txt/xml`：30 passed；最终相关读取 `legacy-targeted.txt/xml`：71 passed。最终统一源码 `browser-final-code/browser.json`：手机周与桌面月 2/2，`source_unchanged=true`；`delivery-verification.json` 从原输入独立核对两份页面全部 6 行。各 `*-receipt.json` 保存实际页面行与内部值验漏，`*-ordinary.md` 为实际下载字节，`*-visible.txt` 为页面可见文本 | R5 工程断言、原有相关回归和实际普通入口通过；最终整仓结果由主验收统一登记 |

正常文献 DOI、用户数字、反例及限制仍显示。普通正文从生成阶段不再写内部身份，完整审计和原来源绑定仍保存身份。`load_report` 和历史正文／下载存储没有清洗或回写。原测试中要求在普通正文打印 `fact_id` 和适用声明 ID 的两处断言已被正文无内部值、用户限制句仍在、审计原身份仍在的断言替换；旧运行的原字节断言保留。

当前 `create_report` 的唯一正文生产调用是 `_assemble → render_report`，同时验证了 `render_question_report` 的历史问题格式生成分支。已经保存的旧正文由 `load_report` 原字节返回，不重新渲染。`render_legacy_report` 是更早的无 `questions` 载荷兼容渲染器，本轮没有将旧载荷或旧下载重生成为新报告。

补充 R4 旧格式审查：无 `reading_ref`、但保存了完整 `multi_period` 冻结引用的早期报告，原 `read_reading` 会恢复全部问题、原始多期对象与分析。`test_legacy_lazy_report.py` 的两项基线实际失败后，改为只读原内容目录和问题标签／当前权限所需主张身份，全部轨迹与原始问题仍按需取原引用。没有当前主张索引的版本也保留必要前提与原适用范围，未将历史资料检查静默删除。`legacy-lazy-before/after.txt/xml` 为 2 failed→2 passed；后续 71 项读取、审计、重建及目录回归全部通过。历史正文、格式版本和原存储字节不变。

最短软件复测：

```bash
.venv/bin/python -m pytest tests/integration/test_report_prose_20261201.py -q
```

真实入口复测（公共库路径为已获合法副本，不写原库；省略 `--knowledge` 时只核对个人事实，DOI 正向检查在公共库副本场景执行）：

```bash
LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu \
.venv/bin/python -m tools.report_prose_product_browser \
  --output /tmp/healthzip-report-prose-new-run \
  --temp-root /tmp/healthzip-report-prose-workspaces \
  --knowledge /path/to/legal-public-library-copy \
  --chromium /home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux-arm64/chrome-headless-shell
```

浏览器环境前三次启动未进入产品断言：默认 Playwright 指向未安装的 1254；显式 Chromium 1255 缺 `libatk-1.0.so.0`；加入已有本地库后仍缺 `libatk-bridge-2.0.so.0`。改用已安装的 1248 headless shell 及已有本地共享库后完整重跑通过，首次通过见 `browser-r4/`，中间回执见 `browser-final/`，最终统一源码见 `browser-final-code/`（全部产品 Python 源码哈希前后相等）。未安装系统软件，也未重启原服务。只清理了本轮旧尝试的重复公共库副本，保留最终两个副本和全部训练数据库、回执、普通正文与下载；清单见 `temporary-copy-cleanup.json`。
