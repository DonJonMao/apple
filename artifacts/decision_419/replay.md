# 在隔离副本重放 4.19

[返回离线对照](index.html) · [验收与异常](acceptance.md) · [重放脚本](scripts/replay-environment.sh) · [补丁](healthzip-4.19.patch) · [回滚](rollback.md)

本批输入由任务书描述和仓库夹具重建，未取得最初独立探针的数据库或证据包。下方分开核对归档原件和重新签发。重放会产生新的临时路径、签发时刻、随机标识与耗时。对同一份签发比较原文、回执、下载及重开字节，对不同库比较业务输入、事实、证据指向和实际落点。

## 只核对已交付的原件

在已备好 Python 和 pytest 的环境中运行。将 `D` 设为解压后的 `decision_419` 目录，保留子目录结构。第一条校验清单需要 GNU Coreutils。第二条运行标准库核验脚本及独立评审的 6 条归档断言，无需启动工作台、浏览器或数据库。

```bash
D="$PWD/artifacts/decision_419"
(cd "$D" && sha256sum --quiet -c SHA256SUMS)
bash "$D/scripts/replay-environment.sh" evidence
```

- [自动语义核验](scripts/audit.py) 对照输入、工作组、实例、时刻、修订、身体两端、屏幕文字和签发原文。跨库的 UUID 按首次出现顺序建立一对一映射以保留引用关系。实际点击落点仍在各自库内按 UUID 核对。[结果](checks/semantic.json) 统计的下载比较只涵盖脚本列出的目录。
- [记录页核验](record/verify.py) 检查原件内的 25 组导航和输入前后状态。[训前核验](pretrain/verify.py) 比较 48 对服务输入、签发和 14 对浏览器样本，另验受控刷新与锁定。两批样本部分重叠。
- [独立初审](independent/test_evidence.py) 检查保留的 `before` 和 `after`。补修后的后蹲月报、配对和记录焦点在 [final](independent/final/receipt.json)，由总核验脚本另查。初审中指出的阅读问题仍保留在原评审里。

## 新建副本并重新签发

从 HealthZIP Git 仓库根目录执行。需要本地已有 `d1210885`，旧报告兼容重放还需 `8be21816`。脚本用 `git archive` 导出 4.18 基线及独立候选副本，在候选副本内校验和应用本包补丁，不改工作区源码、索引、分支或已有数据库。副本使用候选版的夹具和脚本，通过 `PYTHONPATH` 选择产品源码。浏览器同时指定待测副本的应用入口。

本轮环境是 Linux、Bash、Git、Python 3.11.7、Node 20.19.5、Ruff 0.17.4、项目 `.venv` 内的开发、界面与测试依赖、Playwright 和可运行的 Chromium。工作台浏览器脚本优先使用本机已安装的 ARM64 headless shell 1255，其他机器需有 Playwright 可正常启动的默认 Chromium 和相应共享库。脚本不会安装依赖或下载浏览器。全量分片的临时输出在本机约 4.4 GB，完整重放还需为其他库和截图预留空间。

```bash
D="$PWD/artifacts/decision_419"
R="$D/scripts/replay-environment.sh"
libs=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu
if test -d "$libs"; then
    export LD_LIBRARY_PATH="$libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
bash "$R" prepare
bash "$R" all
```

若包在仓库外，只需改 `D`。每次运行都会报告新的 `.local/replay419-XXXXXXXX` 路径，`prepare` 和 `all` 各自独立。`prepare` 只核对副本、补丁正反向可应用及 Python 导入位置。`all` 逐项执行下表，最后在本次结果目录重做总语义核验，写入 `semantic.json`。执行时保留 `run.log`、`output/` 和本轮临时合成库。遇到中断可保留该目录，在新目录重跑相应项目。不要把任何个人库放进临时目录。

## 按需单独复现

以下命令任选一条，沿用上面的 `R`。单项运行会自动准备新副本，彼此没有前置关系。

| 命令 | 重放内容与新结果位置 |
|---|---|
| `bash "$R" tests` | 以当前断言运行 4.18 的周报、普通动作、训前和 Node 事件处理。保存 `pytest-before.log`、`node-before.log`，要求出现行为断言失败。随后对 4.19 跑同一批 Python 用例、Ruff、Node 全部组件检查、JS 语法和 Python 编译。归档中较早的红测用例数量可能更少。 |
| `bash "$R" reports` | 两侧分别重放 42 份服务签发、16 个手机生成入口、26 个历史直达用例和 15 组训前。浏览器结果在 `output/{before,after}/{web,entry,training}`。另验桌面生成、解释等待与失败、计划修订 60→65 kg、睡眠和心率。用新建的普通周报库副本实际选择并提交一次部位确认，检查旧报告、新签发和唯一事件。 |
| `bash "$R" compat` | 由 4.17 和 4.18 各签发 ordinary、W02、M01 三例，再用 4.19 读取冻结库副本。每例服务重开 31 次，浏览器分别以 390 和 1440 宽下载并比较全文及账本。见 `output/compat/{417,418}/{old,new}`。 |
| `bash "$R" holdout` | 划船与下拉、四组杠铃弯举、跨年后蹲依次生成周报、月报、训前，点击查看和实际聚焦。见 `output/{holdout,arms,independent}`。只重建基线及最终版，开发中间版本的真实原件随包保留。 |
| `bash "$R" record` | 25 组记录浏览器流程，含手选、草稿、进行中、热身、重复动作、空组、锁定、实填休息和实绩回传。另跑月报衔接、历史回顾和候选采纳。查看 `output/record/{before,after}/summary.json` 与各例 `receipt.json`。 |
| `bash "$R" pretrain` | 两侧 48 对服务、14 对浏览器、内存桩刷新和迟到说明、9 组多视口工作台回归。检查 `output/pretrain/index.html` 与同目录原始回执。 |
| `bash "$R" full` | 运行 `tools/monthly_pytest_shards.py` 的 12 个隔离分片。见 `full/summary.json`、两份源码快照、分配表及各分片的节点、日志和 JUnit。检查全局收集、实际开始和结束的节点完全相同以及 `all_passed`。 |
| `bash "$R" scale` | 用 `tools/repair_personal_fixture.py` 创建两年合成库，再用 `tools/monthly_report_v3_scale.py` 扩展目标数据。复制随包的 [规模脚本](scale/run.sh) 到新目录，显式传入新建的 `source`，防止沿用旧路径。见 `output/scale/summary.json`。 |

历史重开取首次和后续 30 次的 p95，后者为升序第 29 项。浏览器从点击历史按钮计至目标 ID 在 DOM 中且 Streamlit 空闲。每次下载单独计时并逐字节核对。首次不超过 3 秒，热 p95 不超过 1 秒。未重置操作系统缓存，不对首次生成或热生成设产品门槛。尽量避免与其他高负载任务同时测量。

## 从证据回到操作

1. 对照 `before/web/load` 与 `after/web/load` 的 `inputs.json`、`report.md` 和 `signature.json`。读手机首屏后点开的 `body.png` 与 `other-end.png`，核对两天的上斜工作组、450 分钟和修订。再查 `history.json` 中的三条动作落点。
2. 对照 [记录现场](record/index.html#signed) 的周报、训前、原组、点击后的表单和下一份周报。观察对象可落在第 2 组，开始记录的实际焦点应与原计划第 1 组一致。只填了结束时刻时，不从缺失时刻推断前序完成量。
3. 查看 [留出样本](independent/README.md) 与 [补修后月报](independent/final/month/report.md)。按 6 个原组复算两个组位的变化，再读 [实际聚焦](independent/final/training/record.png)。不要从单晚睡眠推出恢复状况。

[原始并行批次](scripts/matrix.sh) 仅记录当时如何拆分修后浏览器任务，依赖当时的 `RUN`、`PROOF`、源码路径和空目录。上面的重放入口改用串行浏览器任务，按命令退出状态逐项检查。测试清除产品环境变量，使用回环服务、模拟业务时钟和隔离合成库。解释延迟、失败与迟到回复均为进程内控制。未调用真实模型，未组织真人盲读，也不从屏幕坐标推断真人误点率。
