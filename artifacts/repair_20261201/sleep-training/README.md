# R2 / R3 软件回执

所有健康和训练数据均为合成；该专项与浏览器使用独立数据库和公共库副本，未写私人健康数据库或用户PDF，未部署、重启生产或推送。整仓曾误向默认公共库增加12条检索审计，详见主验收的执行隔离偏差记录，不将专项隔离结果泛化到整个执行过程。

| 条目 | 用户操作／数据 | 预期结果 | 旧版实际结果 | 修复位置 | 新版证据 | 结论 |
|---|---|---|---|---|---|---|
| R2 | 同设备同前史同首原工作组，11/17观测355分钟、10次，只改变完整性；另导入原Goal六场与缺睡眠记录 | 完整主睡眠才计完整夜及其分组、支持、反例；片段仍显示原组及观测分钟，完整性缺字段保留未知；参考只取此前同口径合格观测并显示覆盖 | 不完整主睡眠计作1夜；缺完整性使已有主睡眠分类丢失；仅两次前史也称“比平时短” | `science/state.py`、`analytics/sleep_strength.py`；既有紧凑投影、报告正文和正常阅读消费新字段 | `behavior-baseline.xml`的三个完整性/稀疏旧行为失败；`regression-final.xml`共116项通过；`browser-final/receipt.json`记录桌面周报、手机月报的后台生成、355分钟片段、11/17冻结原组及实际下载 | 通过。原Goal六场6场6夜、较短/已记录参考范围各3场、中位数9/10、差−1、11/17反例；独立28夜插值；三周均10次；RHR月70 bpm／4天；缺睡眠不丢力量记录 |
| R3 | 11/3、6、10日18:00可比训练，6日无睡眠；17:55签发、17:58到达测量，18:00完成A、首次选B、18:01签发 | 实际训练间隔96小时；可选睡眠配对间隔168小时且明确区别；旧建议不读晚到数据；全场已开始且B首组尚未开始；A不进入B历史和规则 | 间隔只沿睡眠配对序列计算得168小时；A完成后B仍标“首组开始前建议”。签发冻结和动作独立的原规则已有正确行为，保留回归 | `analytics/sleep_strength.py`、`training/current.py`、已发布力量组件 `workbench.js` | `behavior-baseline.xml`间隔失败、`session-phase-behavior-baseline.xml`阶段失败；`preserved-baseline.xml`既有6项通过；`regression-final.xml`116项通过；`js.txt`4项通过；`browser-final/receipt.json`正常picker、两场历史、晚到测量、A/B实际控件与旧建议字节核对 | 通过。已有34 kg／8次／RIR2候选在增加不完整主睡眠后不变；无恢复评分或新数值权限 |

最短核心命令（不依赖私人库）：

```bash
.venv/bin/python -m pytest tests/science/test_sleep_strength_completeness.py tests/integration/test_current_training_session_phase.py tests/integration/test_repair_sleep_strength_report.py -q
node --test tests/training/strength_picker_events_check.cjs
```

真实入口命令（需要Playwright及Chromium系统依赖）：

```bash
LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu \
 .venv/bin/python -m tools.repair_sleep_training_browser \
 --output /path/to/new-public-receipts \
 --temp-root /path/to/new-synthetic-workspaces \
 --browser-executable /home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux-arm64/chrome-headless-shell
```

`behavior-baseline`和`session-phase-behavior-baseline`在保存的f45c96d3源码副本上使用最终新断言重跑，共5个真实行为失败，均有具体旧输出。`preserved-baseline`使用原测试，原六场、同夜两训、多组和原签发读取共6项通过。早期`baseline.xml`为探索记录，还包含一个新增计数字段不存在的失败；该项不列为旧行为缺陷。最终行为证据以上述明确命名文件为准。原完整性未知测试把未知写成False的旧断言已改为None，并保留未知依据/无声明断言；原“平时/典型”文案断言改为已记录参考范围，原数值、日期与反例未删。

浏览器失败均已定位并重跑：1255缺`libatk`是环境启动失败；第一次历史时钟wrapper遗漏bridge时钟导致会话发生时间晚于冻结截止，是夹具时钟失败；规范化RHR单位为`beats/min`，一次脚本误期待`count/min`是断言错误。最终使用1248及现有动态库，`browser-final/receipt.json`两种报告和训练流程均`completed=true`。失败过程留本地运行日志和`browser-training-r3/r4`合成诊断，不作为产品失败或成功。

后续以最终睡眠点投影再跑真实页面：`browser-hover-final-r3/receipt.json`在桌面周报和手机月报均通过实际指针悬停，Plotly显示“该次主睡眠记录到 355 分钟，整夜时长未知”；同时重新核对冻结原组和实际下载。第一次读取了异步换图前的旧trace，后续使用选中body身份及实际新customdata等待；第二次对SVG使用`inner_text`失败，改用`text_content`，均属浏览器脚本问题，未改产品逻辑。核心最短pytest最终为18项通过，见`core-final.xml`。

这些软件断言不授予个人因果、数值处方、专业审核或真实人体效度。完整源代码身份见`source-hashes.json`；全仓最终身份由主验收清单另行固定。
