# F1 / F3 验收

全部pytest和产品命令从 `/home/sn_maozhifang/healthzip-final-repair-validation-20261201/isolated` 启动，`PYTHONPATH=src:.`。基线另指向精确 `d935f1d8b591a3efcb0322f797d731373bc74128` 归档源码；两者实际导入路径已在运行前核对。默认知识路径为已有合法测试副本；本组记录、知识审核和浏览器工作区均为独立合成输入。未使用用户健康库、用户PDF或模型配置。

| 条目 | 旧行为 | 修复与用户结果 | 测试与真实入口 | 证据 |
| --- | --- | --- | --- | --- |
| F1 | 同场同目录A已做完一组，B未开组；同器械及另一台器械均把A列为B已开始组。 | `current.py`仅用稳定场次、实例和组身份生成所选实例phase及实做引用；原catalog范围的症状／质量／冲突检查继续保留。组件显示“本场训练已开始，当前这次上斜史密斯卧推的首组尚未开始”，当前实例0组／全场1组；B完成后，其实做引用只有B，全场含A、B。缺实例身份时只说可确认范围与归属未知。 | `test_final_same_catalog_instances.py`；真实页面继续A→完成A→正常目录“再次添加此动作”→选B建议→完成B→再签发，逐项比对实际签发payload与组件DOM的实例、组引用。计划目标、原同动作历史、撤销／更正与旧冻结不变；正常34 kg／8次／RIR2维持，A有疼痛时仍限制B。 | `baseline.xml`：F1三个旧行为红灯；`browser-final/instance-receipt.json`含前后原签发payload、页面文字、DOM稳定身份、旧签发不变；`js.txt`包含未知身份的保守说明。 |
| F3 | 已知徒手、负荷None的三个原组被拆为三表，并显示“负荷口径未确认”。 | `strength_groups`沿用底层已知`bodyweight_no_external`语义；普通标题、组表和点选冻结原组均显示“徒手／无外加负荷”，保留None，不写0 kg、不估人体受力。9/9/8→10/9/8为一张表／六条原组，明确只有第1组多1次；每组日期与RIR/缺项可查。 | `test_final_bodyweight_report.py`；手机周报／桌面月报正常后台生成→展开一张徒手组表→真实点击历史训练点→核对该场三个冻结组→实际下载。附重10 kg、辅助0 level、数字外重0 kg、未知口径和无法对应的重复实例分别保留，原单边30 kg样例通过。 | `baseline.xml`：F3三个旧行为红灯，重复实例不误配原行为绿灯；`browser-final/*bodyweight-receipt.json`有全部原始输入身份、六行实际表格、点选的三条冻结组引用及下载SHA；`*bodyweight.md`为实际下载字节。 |

基线为 **6 failed / 1 passed**。首轮更广回归 **96 passed**（100.71秒）；最后增加冻结原组详情与正向审计断言后，核心及原单边30 kg普通正文 **16 passed**（13.82秒）。本组JS **4 passed**，Ruff通过。旧版新增夹具最初一处器械返回字段名误用已修正后重跑，未将该脚本错误算产品缺陷；正式baseline中的每个失败均对应真实用户行为。

最短复测：

```bash
cd /path/to/isolated-checkout
PYTHONPATH=src:. /home/sn_maozhifang/apple/.venv/bin/python -m pytest -q \
 tests/integration/test_final_same_catalog_instances.py \
 tests/integration/test_final_bodyweight_report.py \
 tests/integration/test_daily_advice_contract.py \
 tests/integration/test_report_prose_20261201.py
node --test tests/training/strength_picker_events_check.cjs
```

真实入口工具：

```bash
LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu \
 PYTHONPATH=src:. /home/sn_maozhifang/apple/.venv/bin/python -m tools.final_instances_bodyweight_browser \
 --output /path/to/new-public-receipts --temp-root /path/to/new-synthetic-workspaces \
 --browser-executable /home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux-arm64/chrome-headless-shell
```

此工具只固定报告的显示时钟，普通训练与签发用实际时钟；未替换导入、训练事件、建议业务、后台报告、冻结或下载。浏览器的同目录A/B及两种报告均`complete=true`。完整整仓结果和最终全局源码身份由主验收统一固定，专项数量不与整仓重复累加。

统一源码冻结后重跑的正式回执为`browser-final/browser.json`：同目录A/B、手机周报、桌面月报三项均`complete=true`，两份实际下载均与各自冻结正文逐字节相同；实际图点分别回到当前场三个原组。运行前后产品Python、app及训练组件JS聚合SHA均为`36aa12dbdfb79feddf8128a63c6feab84e2e28d58828c8573055508bba510ac1`，`source_unchanged=true`。早期`browser/`保留为修复过程证据，最终验收以`browser-final/`为准。

独立阅读审查另换输入核对：保存时刻 `2026-11-17T10:10:00Z`，手算上海18:10、纽约（UTC−5）05:10、Kiritimati（UTC+14）次日00:10，三个显示均相符；撤回明确“已撤回”而不催重新确认，来源修订失效明确变化原因并提示重新确认。原观测可见与事后确认的两时钟保留，未知先后未补成练前。向紧凑审计加入模拟10KB原source及declaration，投影保留状态／身份而排除这些大字段。相同scope的两个窗口×两个原组共同限制只打印一次；仅第2组的限制不扩给第1组；改变一组的来源后，同字限制按两个真实scope分别保留。只读脚本直接调用 `sleep_confirmation_label`、`sleep_declaration_label`、`compact_sleep_strength`、`_sleep_strength_lines`，未修改产品。随后从同一隔离cwd执行 `PYTHONPATH=src:. /home/sn_maozhifang/apple/.venv/bin/python -m pytest tests/integration/test_final_report_reading_boundaries.py tests/integration/test_final_sleep_zip.py -q --disable-warnings --maxfail=1`，**17 passed／23.77秒**；未发现本范围残留问题。

F2/B4独立交叉审查核对了逐目标的方向、完整／部分覆盖、限定条件与来源身份；A的相反绑定只影响A，B/C保持各自方向。另换输入发现并由主验收修复一处B4归因边界：合法定义已覆盖时，重复NC定义或人群不适用的重复定义不能解释真正缺失的方法／范围依据。原NC反例实际输出保存在`cross-review-guidance-before.json`；修复后以NC及人群两种独立输入复跑，`cross-review-guidance-after.json`中两项均`complete=true`，合法定义保留，缺项精确仍为`method_assumptions`与`scope_limit`，不再发出无关许可／人群提示，个人记录缺项独立保留。本审查未修改产品代码；固定21题及最终整仓由主验收统一记录。

最终F2两edge定位小改另经只读复核：每个binding携带其实际edge的span身份与edge引用，方向引用按确切目标筛选；收据逐句保留binding自身页／段定位。`test_same_claim_two_edges_keep_each_targets_own_original_locator`以同一claim的A仅第1页、B仅第2页及可读人群／暴露／结局为断言，未发现该条残留问题，未扩大场景或修改产品／测试。
