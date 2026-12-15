# HealthZIP 4.25 · 记录不被覆盖，报告能查到原组

> 本文保留 f5fbbbb8 的候选版本记录。当前产品修正、独立反例、重跑结果及回滚说明见[4.25 独立验收](../artifacts/decision_425/README.md)。

2026-12-15　｜　基线 cda61244，分支 feat/healthzip-monthly-v3。适用范围为本地离线文件、Apple 健康 ZIP 导入和力量训练工作台。

## 升级前

- 保存当前源代码和数据库的一致备份。先把旧离线文件内的训练同步或导出备份，关闭所有旧记录页，再从新版下载离线记录页。旧文件本身没有新版的写入保护。打开不同文件路径时，浏览器可能使用不同的本机存储，需要时从备份恢复。
- 本次有本地数据库迁移，仓库迁移修订号 10 升至 11。新增运动能量核对状态，保留原始修订，处理可确认的旧重复。没有可靠身份的旧运动不自动追溯合并，已丢失的历史原始记录不会凭空重建。旧附属事件缺少批次依据时保留待核。
- 回滚时先备份升级后的数据与新签发，另用旧程序和升级前数据库副本。旧程序读取新库没有保证。禁止用旧备份直接覆盖有新训练记录的库。

## 用户可以怎样核对

| 操作 | 应看到的结果 |
| --- | --- |
| 用同一浏览器同时打开两份共享本机草稿的新版离线页面 | 第二页暂停编辑。选“在此页继续记录”后，等待在途操作完成，重读最新实绩与草稿。双页均不支持可靠互斥时会暂停编辑。 |
| 记录热身中止，再打开同一任务 | 最近完成的工作组和最近限制分别保留。适用限制尚未解除时暂停进阶，仍可手动记组。正常热身不会清除已有的受限尝试。 |
| 单侧动作重新核对并采纳计划调整 | 在操作处查看侧别、器械、工作组和计划值，采纳后焦点返回回执。实绩仍由用户填写。 |
| 同一场 60 分钟跑步后来补上能量 | 核对到同一运动后仍为一场。能量有冲突时在运动记录中查看单位和候选，确认前不计争议值。已选体重不因元数据重新排列而失效。 |
| 从旧场次对照返回动作进展 | “返回最近完成记录”会同时更新两个选择框及对照结果。中止另列，时间并列时保留手选。 |
| 本周两条记录在同一时刻 | 切换“比上次”和“比上周同期”。两条都可追溯，实记场数和可比场数分别显示。月报不会自动选中其中某一场。 |
| 自由训练中途开始确认条件 | 断点提示明确标出缺失端和已确认端。两端记录可查，旧的缺项不会算在新组上。 |
| 13 场、117 组月报 | 当有唯一连续回落的组且条件可比时，先说明该组的变化，其他组另列。标题下面的最近五条记录可逐点查看。多个候选、不同条件或覆盖不足时保留完整分组。 |
| 动作移到另一动作之后 | 可核对换序前后原组。原位置的 12 次分开看，新位置 9→8 次。先遵守现计划与当天限制，不能仅凭换序确定原因。 |

## 设计依据

借鉴 [Strong 的组类型](https://help.strongapp.io/article/166-set-tags)和 [Hevy 的历史参照](https://help.hevyapp.com/hc/en-us/articles/36011896355479-How-to-Use-Previous-Workout-Values-to-Improve-Performance-in-Hevy)，把训练任务、实绩和限制分开。借鉴 [Apple 健康的重点与趋势](https://support.apple.com/en-euro/guide/iphone/iphe3d379c32/26/ios/26)，在长月报里提供短图与原组入口。[Dropbox 编辑冲突的说明](https://help.dropbox.com/organize/conflicted-copy)强调保留冲突版本。这里同源标签页使用独占编辑与手动移交，不提供云同步。[Apple 的对象标识与同步版本](https://developer.apple.com/documentation/healthkit/hkmetadatakeysyncidentifier)用于理解身份与属性的区别，本项目仍仅处理本地 ZIP。

## 验收与复现

- 使用独立合成库和模拟时钟。最终 Python 4,565 项全部通过，较基线多 47 项。8 个分片的收集、执行及结束节点一致，运行前后源码摘要相同。Node 22 项、Ruff、两份 JavaScript 语法和 Git 空白检查通过。专项之间有重叠。测试环境存在 pytest 插件兼容提示。
- Chromium 用共享存储双页等 9 个场景核验离线移交与保护，另走 6 条练前与采纳路径。动作进展在 390、1440 宽重置场次，核对实际输入框和数据库不变。Apple 侧检查 11 组输入，其中 10 组用于运动、体重和附属事件，另一组跨批次活动摘要原行保持原行为。另从 4.24 实际创建的 8 个合成库迁移并核对历史修订。
- 周月报告通过正式服务生成，经真实 Streamlit 历史入口打开。新旧版本各 5 份签发，分别在 390、1440、320 宽放大 150% 共 3 个视口下载，各 15 次。另 5 份旧签发在两版各读 1 次，合计 40 次下载均与对应签发原文逐字节相符。新入口实点 24 次，核对 36 行原组，包含跨视口重复。此前单独的服务及页面验证不与此计数相加。
- 密集月报在 390×844 上先出现可点击的小图，完整矩阵仍位于下方。安全提示下沿约 571 CSS 像素。320 宽放大至 150% 仍需纵向滚动。早期浏览器测试发现窄屏日期拆行、数值换行使柱底不齐，修正后核对三宽柱底和日期。中间脚本的选择器、版本字段和压缩测试输入大小也曾修正。
- 未验证实体设备、Safari、真实软键盘、读屏器、真实网络波动、真人使用或长期训练效果。未调用真实模型，未接触生产数据。没有重做全部历史规模性能矩阵。生成耗时不作门槛。

已安装项目开发、UI 和浏览器依赖时，在仓库根目录运行。将 CHROME 指向本机可执行的 Chromium。全量分片使用 .venv/bin/python，需为临时库预留空间。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN="$(mktemp -d)"
python -m pytest -q tests/integration/test_*425.py
python tests/training/offline_handoff_browser_check.py --output "$RUN/offline"
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/*check.cjs
ruff check src tests tools app.py
git diff --check
python tools/monthly_pytest_shards.py --output "$RUN/full" --workers 8
```

报告合同更新为 joint-period-report-4.25.0、observation-reading-11、report-reading-view-13 和 working-set-graph-4。练前回顾为 session-pretraining-review-1.12.0。旧签发沿用原始字节和原有展示协议。
