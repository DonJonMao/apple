# R02　离线结束时，逐组核对手机上的改动

**已通过，限下列合成训练、浏览器和本机接收器。** 最短复现为确认 45 kg 两组 11 / 7 次、实际 RIR 都为 2，先同步，断网，把首组改为 8，直接点“结束并保存反馈”。也可保持次数，只将停止原因改为“疼痛”。重连后同时查手机只读字段、导出备份和电脑原组。

| 同一输入 | 4.25 实测 | 4.26 实测 |
|---|---|---|
| 首组 11 改 8 | [重连后手机只读为 8](before/synced/reconnect.png)，[电脑及备份实绩仍为 11，修订 2](before/synced/receipt.json) | [核对 11→8](after/synced/review.png)，确认后再次点结束。[本机待同步两项](after/synced/pending.png)，[只读为 8](after/synced/readonly.png)，[电脑和备份均为 8 / 7，组修订 3 / 2](after/synced/receipt.json) |
| 只选疼痛 | [只读为疼痛](before/pain/reconnect.png)，[电脑原值为空](before/pain/receipt.json) | [逐项核对](after/pain/review.png)并确认，[只读为疼痛](after/pain/readonly.png)，[电脑为 pain，仍是 11 / 7](after/pain/receipt.json) |
| 放弃或返回 | 原页面点击结束后直接关闭，未提供本组选择 | [放弃](after/discard/focus.png)后[回到 11](after/discard/readonly.png)，[组修订维持 2 / 2](after/discard/receipt.json)。[返回检查](after/return/back.png)聚焦首组次数，改为 9 后[重新确认并读回 9 / 7](after/return/receipt.json) |
| 正常对照 | 重按本组“确认完成”后再结束，[手机和电脑均为 8](before/control/receipt.json) | [同样为 8，额外核对次数为零](after/control/receipt.json)。[无改动](after/clean/receipt.json)和[11.0、2.00、45.0](after/equivalent/receipt.json)也不增加组修订 |
| 独立邻近反例 | 同时改首组次数和疼痛、次组 RIR 改为 0，[三项均只改了手机显示](before/multi/receipt.json) | [两张核对卡](after/multi/review.png)可分别决定。[全确认](after/multi/receipt.json)后修订 3 / 3，第二组余力为 0。[仅确认首组](after/mixed/receipt.json)后修订 3 / 2，第二组余力仍为 2 |

## 为什么发生，怎样处理

原版 `src/healthzip/ui/offline_recorder.html` 第 362–388 行仅结束场次。493–528 行把草稿覆盖到已确认列后禁用字段，699–709 行重连保留草稿，错误显示因此持续。基线 `c4c7bd43` 独立重放 8 库，5 例屏幕与电脑不一致，3 个对照一致。另有任务书附带旧探针，其分母单独计算。

- 新版同文件第 253–262、323–357、393–451、490–543 行。只提示实质差异，数字 0 和空白分开处理。卡片逐组显示原值和本机输入，允许明确确认或撤销该组，也能回到所改字段。选择完最后一组后焦点回到场次结束按钮，用户可再看反馈并明确结束。真正从未确认的组显示“确认本组完成”。选择过“保存草稿”的组保留草稿身份，结束后单独折叠。
- 第 367–386、633–697 行。复用现有组校验及事件接口，每次决定为一次本机写入，含事件、当次修订及实际值。先发相关 `edit_set`，再发 `end_session`。服务审计把结束记为 `update_session`，可按同一事件编号核对。明确放弃仅清该组输入。保存失败时暂停编辑，可导出未保存副本。
- 第 358–365、462–488、650–676、856–878、906–990 行。结束后只读实绩取确认值。旧输入另列、可展开、可导出，单独说明电脑历史订正路径。状态按本场事件、冲突和收到的场次修订区分待同步、等待回执、需核对及已同步。旧备份无回执标记时标明尚未核实。服务端仍使用既有修订、身份和幂等检查。

## 验收范围

[主流程 29/29](after/summary.json)和[额外 6/6](extra/summary.json)均使用 Chromium 159.0.8154.6，分例新建浏览器环境、临时 SQLite、正式文件页和真实回环 HTTP 接收器。连接、结束、恢复、导出均实际操作浏览器。故障使用 Playwright 拦截、离线切换或浏览器存储异常注入。组和场次通过第二个 Repository 连接读回。使用固定上海时间 2026-11-22 16:05，37 分钟为用户手填时长。服务专项另用实际相差 37 分钟的开始与结束时间。

- 初次同步覆盖[此前从未连过电脑](after/offline/receipt.json)、[未同步时仅填疼痛](after/pain_offline/receipt.json)、[未同步时放弃](after/discard_offline/receipt.json)、[接管后刷新](after/transfer/receipt.json)。邻近样本另有[确认完成量 0 被阻止](after/invalid/rejected.png)、[不完整数字](after/partial/receipt.json)、[明确清空余力](after/cleared/receipt.json)、[保留草稿](after/draft/receipt.json)、[新组确认](after/new/receipt.json)、[只补反馈](after/feedback/receipt.json)及[直接确认疼痛](extra/control_pain/receipt.json)。
- 依次在[输入](extra/quota_input/receipt.json)、[确认](after/quota/receipt.json)、[放弃](extra/quota_discard/receipt.json)、[结束](after/quota_end/receipt.json)触发写失败。[暂停并提供应急导出](after/quota/write-failed.png)，恢复后重新完成。组修改落库后[丢回执](after/lost/receipt.json)与[结束已落库后丢回执](extra/lost_end/receipt.json)均按原编号重试，未增加重复真实事件。[迟到回执加双页接管](after/late/receipt.json)和[迟到旧目录](extra/bootstrap/receipt.json)不回退。另一连接修改为 13 后，[先暂停结束事件](after/conflict/conflict-choice.png)，选保留电脑端后[同一原组为 13，整场完成](after/conflict/receipt.json)。
- [4.25 导出后恢复](after/legacy/receipt.json)直接使用本轮基线 multi 备份。手机[另列 8 和疼痛，只读 11](after/legacy/legacy-detail.png)，无自动发送。还在同一文件来源直接将 4.25 HTML 换成新版，保留待发结束事件。[升级后界面](extra/upgrade/upgraded.png)及[原草稿](extra/upgrade/legacy-detail.png)显示未确认值。电脑端用 Streamlit AppTest 调用真实“训练历史”组件 `_history`，在“历史逐组更正”将次数改到 8，再选疼痛。原有两次字段回调各增加一次修订，按保存没有第三次写入。[修订 2→3→4 与回执](extra/upgrade/receipt.json)保留同一组 UUID、原结束时间、另一组和场次反馈。[重连后只读 8 和疼痛](extra/upgrade/corrected.png)。这一步为组件操作，未走整站导航。
- 手机 390×844 明暗两色、[桌面 1440×900](after/desktop/review.png)、[桌面暗色大字](after/mixed/focus.png)、[320 宽 150% 浅色](after/narrow/focus.png)及[深色](after/dark/focus.png)核对 Tab 与 Enter 路径。各步骤页面内容无横向溢出，核对按钮高度至少 44 CSS 像素，有可见焦点。[大字只读](after/dark/readonly.png)及展开的旧草稿与输入分区可辨。截屏包括真实视口及独立组元素截图，后者高度随内容变化。
- 原有离线回归包括 [4.25 接续 28/28](regression/integrity.json)、[交接 9/9](regression/handoff.json)、[完整 Chromium 实际前进后退缓存](regression/bfcache.json)、[基础离线](regression/offline.json)、[自定义动作](regression/custom.json)、[公开离线目录包](regression/catalog.json)。[pytest 离线专项 23/23](regression/pytest.txt)中含 6 条新增接收器检查，覆盖 8–12 次计划保持、重试、无效组与冲突拦截。各套件存在交集。旧 interrupted 用例故意在响应交付前关闭原页，Playwright 退出时警告有一项待处理路由，原有恢复及账本断言通过。完整 Chromium 初次因系统缺库未启动，补齐运行期依赖后重跑通过。未改旧断言。

## 复核、复跑与边界

在本目录运行 `python verify.py` 可离线检查存档。原始回执按场景保留 `before`、`draft`、`ended`、`db`、`backup` 等适用字段。以同库的组 UUID、修订、事件号和读回行比对。不同库独立生成随机标识。摘要剔除了连接凭据和私人路径，未交付临时库和原始私有备份。主流程保留关键截图，全量截图和可见正文由以下脚本重新生成。

准备项目开发环境、可运行的 Chromium、中文字体、4.25 和 4.26 两个独立源码目录。使用一个此前不存在的输出路径。

```bash
export CHROME=/path/to/chrome-headless-shell
bash replay.sh /path/to/c4c7bd43 /path/to/4.26 "$(mktemp -d)/R02"
```

[重放脚本](replay.sh)先运行[旧版反例](baseline.py)并生成真实旧稿，之后运行新版产品树中的 `tests/training/offline_finish_browser_check.py` 和[故障与升级补充脚本](additional.py)，再跑离线 pytest 和[证据复核](verify.py)。原有浏览器专项另外运行 `artifacts/decision_425/offline/scripts/run.py`（设置 HZ_OLD_FILE 指向由 cda61244 生成的旧离线 HTML）与同目录 `history.py`（FULL_CHROME 指向完整 Chromium）。其余脚本为 `tests/training/offline_{browser,custom_browser,handoff_browser,catalog_browser}_check.py`，目录检查只读本地公开目录包，不读取个人训练库。

升级或回退前先导出备份、关闭其他标签。回退可用保留的旧版离线文件和升级前备份在独立浏览器配置复核，不覆盖新记录。旧版会重新出现上述显示问题，已发至电脑的组修订需按历史更正处理。未验证实体手机、Safari、跨设备写入互斥、物理掉电或真人理解。未请求真实模型。
