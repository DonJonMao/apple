# HealthZIP 4.26 独立验收

2026 年 12 月 16 日 · [审核基线 c4c7bd43](https://github.com/DonJonMao/apple/tree/c4c7bd432bb116e2176d8a3379d300439ee59a94) → [产品及测试 0320ae88](https://github.com/DonJonMao/apple/commit/0320ae883622fa7d68a55e11034f69f0ac0a1dda)

**11 项在隔离合成环境中均复现、修复并通过正反例与邻近场景验证。** 最终 Python 全量 4,737/4,737，Node 22/22。没有连接个人库、生产服务或真实模型。没有部署。

网页审查可从下表进入对应专项，查看原始截图、操作回执、代码行号、交叉读回及脚本。离线查看请保留整个目录，在本机打开 [index.html](index.html)。页面可切换 11 组对照，检索 145 对同输入周月报及一份菜单签发的完整原文。GitHub 文件页只显示 HTML 源码。

[逐项 CSV](issues.csv) · [回归及环境](verification.json) · [受测文件摘要](source.json) · [原包重放的修前现象](replay/confirm_425.txt) · [修后读回](replay/repaired.json) · [下载原文哈希](replay/sources.json) · [材料校验清单](SHA256SUMS)

## 用户流程和结果

| 项目 | 复现的错误 | 4.26 结果与对照 | 直接证据 |
| --- | --- | --- | --- |
| [R01 · P0 不适跳过](training/README.md) | 卧推热身痛跳未填时间，仍能确认 65 kg × 8 | 旧确认、重签及次场拦截，保留 60 kg × 8–12。第二连接写入限制后也无错误采纳和实绩变更。普通跳过仍可采纳 | [原事务](training/before/transactions.json) · [新事务](training/after/transactions.json) |
| [R02 · P0 离线结束](offline/README.md) | 手机显示 8，备份和电脑仍为 11 | 按组核对后再点结束。确认得 8/7，放弃得 11/7，返回可编辑。保留反馈、待发顺序、同一 UUID 和修订。遗留草稿另列 | [原界面](offline/before/synced/reconnect.png) · [对比卡](offline/after/synced/review.png) · [读回](offline/after/synced/receipt.json) |
| [R03 · P1 侧别](training/README.md) | 双侧同场 4 例中 2 例指错痛停侧 | 4 例均准确，12 个受限请求均拒写。单实例换侧后合法重签保留 | [旧](training/before/side_receipts.json) · [新](training/after/side_receipts.json) |
| [R04 · P1 跑步去重](apple/README.md) | 4.001 km 与 4001 m 双计成 120 分钟、700 kcal | 只计 1 场、60 分钟、350 kcal。距离及时长订正独立核对。不同 ID 同时段仍分开 | [单例与对照](apple/replay.json) · [混合导入](apple/after390/steps.json) |
| [R05 · P1 方向](periods/README.md) | 次组少一场使同向上升误判分化 | 两组最近各增加 1 次，另述记录覆盖，真反向仍分化 | [旧](periods/before/both_up/month.md) · [新](periods/after/both_up/month.md) |
| [R06 · P1 组时序](training/README.md) | 两场时间交错，首组 6→12 写反 | 按组时刻比较，同刻并列，前移时仍为 12→6。手选可返回 | [旧](training/before/cross-390/progress.png) · [新](training/after/cross-390/progress.png) |
| [R07 · P1 中止追踪](training/README.md) | 最近两次只做首组，次组痛停不再可见 | 首组 10→11 和次组待核同时保留。同条件可更新，条件改变另列 | [新进展](training/after/stopped-390/progress.png) · [原组](training/after/stopped-390/original.png) |
| [R08 · P1 换序](periods/README.md) | 两条轨迹只说新位置首末都是 9 | 区分从 12 连降三次和从 6 连升两次，行动、换序日及六组证据对应，不归因于换序 | [下降](periods/after/peak/month.md) · [回升](periods/after/valley/month.md) |
| [R09 · P2 晚间体重](apple/README.md) | 同来源 UUID 的 82、80 kg 均入统计 | 两版待核。选 80 后中位 79、最近 80。独立测量保留 | [选择](apple/after390/weight.png) · [读回](apple/after390/steps.json) |
| [R10 · P2 附属能量](apple/README.md) | 整场 320/350 kcal 不一致，无处理入口 | 整场只计一次，待核时身体与问答不引用。核对后只计所选值。子区间不充当整场 | [核对](apple/after390/energy.png) · [确认后](apple/after390/confirmed.png) |
| [R11 · P2 月内重点](periods/README.md) | 先签周报后 117 组中的唯一连续下降被掩盖 | 上斜第 2 组连续 4 次回落，15、12、10、9、8 可追查，跟进另列。多条同等变化不任挑 | [旧](periods/before/incline_prior/month.md) · [新](periods/after/incline_prior/month.md) · [点按](periods/web-final/incline_prior/month-390/point5.png) |

## 复现与证据边界

- 基线与开始时的目标分支相同。核对原产品 d11055cf 的 976 个文件摘要、4.25 原交付包及本次复现包 540 项校验。先对随包原始证据运行 confirm_425.py，再在独立 4.25 检出运行 replay.sh all 并重验 11 条现象。两次旧断言输出相同。原探针离线 10 例有 5 例差异。修后运行原 train、apple、period 和 read 脚本，用[新断言](check_replay.py)对比输入与产品结果。离线结束改走新的分支验证。
- [训练](training/README.md)每版包含 40 个复现包场景及 12 个独立事务或组件场景，另有 5 次修前、15 次修后浏览器操作。AppTest 操作组详情与进展，正式采纳命令经第二连接读回。附加修正包括缺实重但有明确原计划时的复核、本侧拒写回执保留项号及左右侧。
- [离线](offline/README.md)独立基线 8 例中 5 例不一致，3 例对照一致。新版 29/29 主流程及 6/6 追加流程。用真实文件页和回环接收器，核对手机、事件队列、电脑与导出。故障通过浏览器注入。原离线接续 28/28、交接 9/9、前进后退缓存及目录等通过。电脑历史订正使用 AppTest 组件。
- [Apple](apple/README.md)每版 16 个服务、8 个 AppTest 和 5 个体重样本。另经浏览器上传合成 ZIP、选择与回读。截图为混合情景，含另一场独立跑步，故总场数由 3 降到 2。独立等距单例为 2 降到 1。旧库升级在合成副本中验证。
- [报告](periods/README.md)24 组独立输入，每版 24 月报和 12 周报。[旧新 72 份签发](periods/history.json)在最终源码重开，核对签发 ID、原行及下载字节。另有 8 次旧版、24 次新版和 6 次新版重开旧版的整站访问，共 94 次原组弹窗、76 次下载。独立复核另修正后续痛停被短标题掩盖、相反方向动作提示丢失、下载件的跟进顺序与重复提示。原包重放另存 [218 份原文](replay/)，两组独立签发的 UUID 各自在库内核对。
- 视口含 390×844、1440×900、320 宽，覆盖浅深色、150% 字号、键盘焦点、回到原组及重连。窄屏大字阅读行动需要纵滚。320 宽进展页和练前组件实测 24 px，进入历史详情后的组件仍为 16 px。截图与结构化回执互补。
- 测试均使用合成数据与本地受控许可。未验证实体手机、Safari、系统动态字体、读屏、真人理解率、实际训练效果、真实模型、真实 Apple 个人导出、真实网络波动、物理掉电、跨设备写入互斥及生产迁移。各专项有重合，样本比例不能推断实际发生率。

## 最终回归和耗时

[全量回执](verification.json)记录 18 分片，实际收集、开始、完成、通过各 4,737。失败、跳过、重复、漏跑、预期失败和意外通过均为 0。独立比对各片节点集合及结果，每个节点在收集、开始、完成中各出现一次。节点哈希按完整 nodeid 排序后每行一个，UTF-8 编码，末行含换行。源清单覆盖 src、tests、tools 和入口、项目及 Streamlit 配置，共 983 项。测试前后与 Git 对象一致。SHA-256 为 `6f55974701fe6f55bbea82525ed47423cef61a742850514ef6619fbdfe4c3dcb`。

未改原测试。新增 122/122（训练 40、Apple 52、报告 24、离线 6），4.25 专项 97/97，均已在全量内。Node 22/22。Ruff、脚本语法与 Git 差异检查通过。

| 服务级合成规模 | 首次生成 | 生成热读 p95 | 首次重开 | 重开热读 p95 |
| --- | ---: | ---: | ---: | ---: |
| [11,680 健康样本、1,672 组](timing/personal.json) | 7.087 s | 0.137 s | 0.038 s | 0.151 s |
| [11,680 健康样本、2,599 组、918 重点原组](timing/targets.json) | 24.773 s | 0.270 s | 0.258 s | 0.301 s |

每种各生成 31 次、历史读取 31 次，首个样本单列，其余 30 次的第 29 小值为 p95。下载一致。生成耗时只观测，尤其大样本首次生成仍需约 25 秒。两组首次重开均在 3 秒内，热读 p95 均在 1 秒内。

**过程中遇到的问题**　首次整套试跑 4,711/4,713。相反方向动作的分化提示丢失，已修复。新增体重检查把读数对象直接与数值比较，已改取 kg 字段，保留 80 kg 期望。补齐场景后重新全量通过。早期 Chromium 缺少运行库，补依赖后全包重放。一次离线独立复测误将 HTML 用作旧备份，改用实际旧版导出 JSON 重跑。旧 interrupted 场景主动关闭页面时出现待处理路由提示，恢复及账本断言通过。追加的串行总重放在离线主流程已完成 25/29 时被 SIGTERM 终止（退出码 143，来源未确定），不计作通过。改为并行启动相互独立的套件，各自使用新的临时目录和数据库，并单独复跑离线套件。最终 pytest 有 1 条既有 JUnit xunit2 与 record_property 不兼容的警告。Streamlit 裸组件探针有上下文和旧参数弃用提示。

## 升级与回滚

1. 本次只在独立副本验证。升级前先停止写入，留存一致的原库备份、离线导出与签发下载，查清待发操作。用[只读影响预览](apple/upgrade.py)检查拟合并或待核的行。预览聚焦身份冲突，单行新增测量修订单独检查。勿公开个人预览。
2. 仓库迁移修订 12→13，签发版本 joint-period-report-4.26.0。[注入中断、回滚、重试与幂等](apple/upgrade.json)已核对 8 条旧修订字节。旧版未保存完整附属记录批次及版本，强制重扫首次见到带版本的曾拒绝值可能需重新确认。旧离线草稿与确认实绩分开保留，可导出并走历史更正。
3. 需要回退时停止写入，先留存升级后的独立副本、所有新增数据和本机草稿。用 4.25 检出配升级前备份在隔离目录回读，单独核对新增记录。避免直接降级写新库、覆盖新记录、重签或删除历史。回退代码会恢复旧版的采纳与草稿风险。

## 如何复核

在完整仓库根目录运行。离线查存档只需 Python 3.11+，可去掉 --source 以单独验材料。浏览器检查另需 Playwright 与可运行的 CHROME。不要用 Python 优化模式。

```bash
A="$PWD/artifacts/decision_426"
python -B "$A/verify.py" --source "$PWD"
python -B "$A/verify.py" --browser
```

实际重放需两个完整隔离检出，包含 Git 元数据、模板、合成夹具、decision_424 与 decision_425。使用项目开发环境和中文字体。BASE 为 c4c7bd43，KIT 为用户提供的 HealthZIP_425_Repro.zip 解压根目录，CHROME 为 Chromium 可执行文件的绝对路径。原包不重复提交。脚本会生成临时合成库、本机测试回执等，保持输出私有。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
RUN="$(mktemp -d)"
A="$PWD/artifacts/decision_426"
bash "$A/replay.sh" "$BASE" "$KIT" "$RUN/combined"
bash "$A/training/replay.sh" "$BASE" "$PWD" "$KIT" "$RUN/training"
bash "$A/periods/replay.sh" "$BASE" "$PWD" "$RUN/periods"
python -m pytest -q tests/integration/test_*426.py tests/training/test_offline_finish.py
python -m pytest -q tests/integration/test_*425.py
node --test tests/training/*check.cjs
ruff check src tests tools app.py "$A"
python tools/monthly_pytest_shards.py --output "$RUN/full" --workers 18
python tools/repair_personal_fixture.py --output "$RUN/scale/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$RUN/scale/personal.sqlite3" --output "$RUN/scale/targets.sqlite3"
python tools/monthly_reader_scale.py --source "$RUN/scale" --out "$RUN/timing"
```

Apple 迁移及正式界面上传另见 [Apple 重放步骤](apple/README.md)。[总脚本](replay.sh)完整运行原包旧版 all，在独立目录并行执行新版四组探针及离线主流程与补充场景。脚本等待每个子进程成功退出后再做新旧交叉比对。单独重跑见 [离线说明](offline/README.md)。各次都使用新临时目录，报告和组标识不跨库按字符串匹配。
