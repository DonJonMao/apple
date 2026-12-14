# 总览、身体、运动与从空库开始的流程 C

## 怎样读这些材料

`before/` 为 4.22，`after/` 为同一批次的最终候选。打开两个目录中同名的 PNG 查看手机真页面，同名 TXT 包含继续滚动能读到的内容。各子目录中另存了合成 XML 压缩包、增量 JSON、页面状态与账本回执。未收入数据库、浏览器缓存、用户目录、模型配置或时钟二进制。文本里的临时绝对目录已用变量代替。

| 任务 | 先看什么 | 继续核对 |
|---|---|---|
| 06 来源、统计范围 | `stagger1/02-home.png` → `05-via-home.png` | `04-via-body.png`、`06-weight.png`、`body.zip` 和同目录的 `results.json` |
| 06 更新与返回 | `modes/card.png` → `reload.png` → `other.png` | `reload-other.png`、`month-back.png`、`source-removed.png`、`timezone-card.png` |
| 08 运动、导入 | `run1/04-sports-overview.png` → `C/03-workouts.png` | `run1/03-sports-duplicate.png`、`15-unsupported.png`、`16-sync-1.png`、`16-sync-2.png` 和 `C/receipt.json` |
| 09 颜色与可读性 | `charts/chart-light.png` 与 `chart-dark.png` | `charts/chart.json`、`modes/modes.json`、`sizes/sizes.json` 及同名截图 |
| C 空库 → 训练 | `C/00-empty.png` 至 `12-main.png`，再看 `query.png`、`draft.png`、`three.png`、`corrected.png`、`finished.png` | `C/receipt.json` 逐组记录修订、时间、事件、批次、运动和原始静息心率。页面状态在 `C/results.json` |

## 复跑

在配好仓库测试依赖的 Linux 隔离环境运行。使用 Bash、Python、gcc、Playwright 及本机可执行的 Chromium。将 `ROOT` 和 `CHROME` 设为绝对路径。以下命令在交付目录的 `nav` 下执行，各轮必须使用新建的临时目录。不要指向任何实际用户库。

```bash
export ROOT=/absolute/path/to/product-copy
export CHROME=/absolute/path/to/chrome-headless-shell
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
export PYTHONDONTWRITEBYTECODE=1
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for name in $(compgen -A variable HEALTHZIP_ || true); do unset "$name"; done
unset OPENAI_API_KEY ANTHROPIC_API_KEY
tmp=$(mktemp -d)
export HOME="$tmp"
bash replay.sh "$tmp/browser"
python sizes.py "$tmp/sizes"
python judge.py "$tmp/browser"
```

`replay.sh` 通过仓库的 `isolated_app` 启动正式 `app.py`，仅监听本机。每个脚本有独立临时库。在浏览器阻止外站请求并记录异常。流程 C 的所有操作共用同一库。4.22 在 `C` 中缺少直达与返回按钮，脚本经菜单继续训练并保留最后一条失败断言，`replay.sh`、`judge.py`、`sizes.py` 均应返回非零。修后可在产品副本另跑以下测试。

```bash
cd "$ROOT"
python -m pytest -q tests/integration/test_{calendar_cards_423,workspace_calendar_summary,workspace_switching,workspace_summary_ui,workspace_analysis_scope,product_body_conditions}.py
```

`calendar.c` 与 `calendar_app.py` 仅将这些临时应用子进程和 SQLite 的日历时钟平移到上海时间 2026-12-13 16:56 起，时间继续前进。浏览器另设同一天。宿主时钟、产品源代码和单调计时器均未修改。首次模拟并发删源时，库外写入器沿用了机器日期，修订晚于受测时钟，因而未进入当时的可见记录。驱动已改为在同一事务内按最近已提交批次校准这次合成修订的可见时间。只在这一项模拟并发写入时直接操作临时库。其余产品写入都通过正式入口。初次试验见 `initial/base` 和 `initial/pass1`，首批 12 项断言单列，不与最后检查累加。早期窄屏检查只测最外层按钮会漏掉内部省略，现同时检查标签、容器、尺寸及页面横向宽度，保留了第三个候选的截字截图与 JSON。

## 期望与核对方法

- `stagger1` 的 A 表只在 12 月 7、8 日各 91，Z 表在 9–13 日分别为 68、66、64、62、60。两源各自汇总，按覆盖天数优先，其次按最近日期及稳定的来源身份选择。Z 的五天中位数为 64，四个完整日中位数为 65，当日 60 不并入完整日。体重五天平均 80.6 kg，最近一次 80.4 kg。总览与身体入口都应能复算。组内协议、设备变动和总中位数不变的修订有独立服务测试。
- `run1` 与 `C` 检查同日多源，Z 表本周七日静息心率中位数为 61，与换表样本使用不同的记录。游泳 46 分钟在上周，本周跑步 35 和骑行 40 分钟。应分开显示本周 2 次 75 分钟与近 30 天 3 次 121 分钟。导入后按批次核对读入、新增、跳过、来源及实际行数。
- `chart.py`、`modes.py` 采样最终 SVG 的纸面与绘图区、坐标、图例、点、悬停提示和对比徽标。按 sRGB 线性化计算相对亮度比。文字最低 4.5∶1，关键标记最低 3∶1。切换过程保留图的 X、Y 原值。系统及显式浅色与深色、减少透明度、偏好高对比度、强制色、禁用滤镜各有实测。禁用模糊为 CSS 模拟。基线详情有透明纸面，未当作已测得有效对比度。图表数据区最终使用不透明底色。
- `judge.py` 从合成记录、原始事件、界面文本和浏览器样式核对结果。每个版本的 `run1`、`stagger1`、`charts` 对应 32、9、3 个页面状态。模式切换、触控与完整流程 C 属于补测，状态数与断言数分开。所有尺寸测试都实际打开详情与原始明细，手机视口通过触控模拟进入详情。320 宽 150% 使用根字号从 16 到 24 px，未验证实际手机动态字号。

## 最终结果

候选 06，`1235ac29b60ffa0247936e0e2852799f88d200115f301e6f1fd3316ea8ca1e9f`。浏览器检查从 14/28 到 28/28，逐条结果均在 `checks.json`。另有 62 项定向测试通过，见 `after/regression.log`。候选 04 的脚本运行期间首次调整 HOME 隔离环境，Bash 在读取到修改后的末尾时出错。保留 `initial/c04-driver.log`，未计为通过。校验脚本语法后用未再改动的启动器重新跑全部浏览器、尺寸和定向测试，退出码 0，摘要保留在 `initial/c04/`。候选 05 的结果另存于 `initial/c05/`。候选 06 再次从空库重跑各路径，已逐一核对清单内 952 个文件的哈希及全部导出截图、回执与本轮输出，`after/` 只用最后一次候选 06 的结果。见 `after/summary.json`、`after/replay.log`、`after/sizes.log`。

- **06**　旧总览正确显示 64，详情首个设备却是 A 的 91，身体入口还回到近 30 天。新版这两条路径首先展示 64、5 天，另列 65 和 60。体重五日日值平均 80.6 和最近一次 80.4 均可见。手动选择 A 后刷新仍见 91，返回原卡片回到 Z。本月返回仍是本月。删除 Z 后重开旧链接，页面提示记录变化，没有静默改选 A。随后在分析时区改为洛杉矶后打开新卡片，原上海 12 月 7 日的记录已落在当地上周，故本周只有 A 的 1 天 91。同一会话传递点击时的精确截止，浏览器硬刷新时按当前时刻重新核验日历窗口、设备和修订，不能用链接指定历史截止。
- **08**　旧版本周运动详情本就正确，总览却说没有可总结的记录，重复包与全跳过均报四个零。新版总览直接看到本周 2 次共 75 分钟，进入同范围明细，近 30 天仍是 121 分钟。重复包无新增批次，未知类型另有一批读 1、跳 1。身体 85 条，同步后 86，二次同步仍为 86。时长缺失、未结束、部分成功、空包、无效时间和无变动另有定向用例。
- **09**　浅色坐标从 1.146∶1 到 15.748∶1，数据点 4.405∶1。深色坐标从 16.448∶1 到 14.223∶1，数据点 3.542∶1。悬停提示文字分别为 15.748∶1 和 14.223∶1。额外发现的浅色差值徽标从 1.088∶1 到 14.197∶1。在 320 宽 150% 字号下，旧版和第三候选的两个总览按钮都有截字，最终候选的 4 种尺寸共 8 屏均无所查控件溢出。
- **流程 C**　旧版靠菜单绕过了缺失的两个入口，训练本身是正常对照。新版从同一空库完成所有步骤，包括用别名检索、添加杠铃平板卧推，首组 32.5 kg × 8 订正为 10，后两组均为 33.75 kg × 9。RIR 未填、0 和 2 相互独立，结束时为 3 个工作组，修订依次是 3、2、2，组标识和原完成时刻都保留。两版可分别执行 `python reconcile.py before` 和 `python reconcile.py after`。该脚本不导入产品模块，从压缩包独立统计，逐条对照入库的 17 条静息心率、3 次运动和工作组订正事件。两版 `reconciliation.json` 完全相同。

实测使用 Chromium 159.0.8154.6 的手机与桌面视口。未覆盖真实 iPhone、Safari、WebKit、软键盘及读屏器。此处没有真人参与，不提供真人理解率或偏好结论。本分项不调用真实模型，不以页面阅读触发报告分析。
