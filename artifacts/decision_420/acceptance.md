# HealthZIP 4.20 · 从周报到今天的计划

2026-12-12 · `feat/healthzip-monthly-v3` · 基线 `355e8f2f83738563b36279895a7133a9a7c84bf1` · 以下为提交前的验收记录，未执行部署

[28 组手机对照](index.html) · [10 条工作台路径](flow/index.html) · [独立阅读评审](review.md) · [27 个改动文件](files.md) · [复现步骤](replay.md) · [代码补丁](healthzip-4.20.patch)

## 1　计划下限与最近实绩

> 杠铃平板卧推，热身正常且状态未变时，第 1 组今天计划 10–12 次，下限比上次的 8 次多 2 次。
>
> 先确认是否有意进阶，按实际完成情况记录。

[4.19 手机](before/extras/browser/bench_lower/review-390.png) · [4.20 手机](after/extras/browser/bench_lower/review-390.png) · [对照 7–9 次](after/extras/browser/bench_ok/review-390.png) · [本场计划输入](flow/after/bench_lower/inputs.json) · [原组](flow/after/bench_lower/history.png) · [实际录入](flow/after/bench_lower/record.png) · [签发件](after/extras/bench_lower.json.gz)

原来两份计划的首屏图片相同。现在 7–9 次对应“上次 8 次在范围内”，10–12 次对应先核对本场安排。工作台可独立查看原组和计划，定位不会保存。补测了[平板在范围内、上斜低于下限](after/other-views/browser/in_range/review-390.png)、[正好到上限](after/more-phones/at_ceiling/review-390.png)、[超过上限](after/other-views/browser/above_range/review-390.png)。单侧边界、同名歧义、缺失、换重和状态未确认见[专项测试](../../tests/integration/test_training_decision_420.py)及[额外对照](checks/holdout-green.log)。没有从过去实绩推出新目标。

## 2　最近持平之前发生过什么

> 最近两次均为 6 次，低于 11 月 16 日的 12 次，看第 1 组能否回升，记录实际休息和动作执行。
>
> 回升会削弱持续偏低的判断，不必追回高点。

[4.19 周报](weekly/before/level_after_drop/history-390.png) · [4.20 周报](weekly/after/level_after_drop/history-390.png) · [11 月 16 日原组](weekly/after/level_after_drop/finding-2026-11-16.png) · [修前训前](before/signals/level_after_drop/review-390.png) · [修后训前](after/signals/level_after_drop/review-390.png) · [未签周报](after/signals/level_after_drop_unissued/review-390.png) · [三场均为 6 次](after/signals/level_alone/review-390.png)

原来有周报时首卡仅显示 6→6。现在有无签发都保留 12→6→6，周报标明本周只有一场。三场都为 6 次时单列今天的范围，不写此前回落。七条轨迹分别用无报告、仅周报、仅月报、两者都有重放。另测早先 55 kg 的 12 次不能作为后来 60 kg 两次 6 次的参照。更换动作顺序、补录、无效订正和同刻歧义沿用有效性限制。[周报证据与点击](weekly/README.md) · [签发件](after/fresh/level_after_drop.json.gz)

## 3　平板改重后，上斜仍需核对

> 杠铃平板卧推，计划改为合计外重 65 kg，按新负荷另记。
>
> 状态如常且热身正常，轮到上斜哑铃卧推时核对第 1 组，记录前序完成量和实际休息。

[4.19 首卡](flow/before/dropTrue/controls.png) · [4.20 首卡](flow/after/dropTrue/controls.png) · [核对平板](flow/after/dropTrue/plan.png) · [查看上斜](flow/after/dropTrue/history.png) · [录入平板](flow/after/dropTrue/record.png) · [保存结果](flow/after/dropTrue/recorded.json) · [次周原文](flow/after/dropTrue/next/report.md) · [60 kg 对照](flow/after/drop_original/controls.png)

原来 65 kg 首卡丢失了上斜的复核入口和改判条件。现在上斜原组显示每只 20 kg、12→10→8 次。只存平板 65 kg × 9 次、余力 2 后，上斜仍待观察。另一组[补验](followup/README.md)中上斜从 8 次回到 10 次，次周和 12 月 8 日训前只把对应组标为回升，未填写的夹胸继续待观察。双换重、未排入、相关不适分别处理。工作台 10 条路径含 4 条完整保存，修前 418/429，修后 429/429。[工作台核查](flow/README.md)

## 4　次数相同，余力变化

> 杠铃平板卧推、上斜哑铃卧推、绳索夹胸第 1 组次数没变，各项的自报余力减少（3→2→0 次）。
>
> 一起记余力和实际休息，看变化是否重复。

[4.19 手机](before/signals/more_effort/review-390.png) · [4.20 手机](after/signals/more_effort/review-390.png) · [反向变化](after/signals/less_effort/review-390.png) · [保持 3 次](after/signals/steady_effort/review-390.png) · [周报](weekly/after/more_effort/history-390.png) · [仅上斜变化](weekly/after/incline_effort/history-390.png) · [上斜原组 RIR 0](weekly/after/incline_effort/finding-2026-11-25.png)

原来三种余力对应相同摘要。现在按动作、工作组位和修订分别画出自报变化，不相加。0 是有效值，缺中间或末次、全缺、只有区间时不做精确对照。只看当前可比的同次数尾段，最多三场。先回落再持平时，复核回升优先。自报不证明努力相同。周报两项专项 27 项，连同相关既有回归通过 [115/115](weekly/green-final.txt)，6 对签发、48 个视口和 72 个原组或行动证据落点详见[记录](weekly/README.md)。

## 5　睡眠时长和记录覆盖分别核对

> 今天 07:00 结束的主睡眠记录为 3 小时 45 分。
>
> 此前同源 3 晚中位数 7 小时 30 分，不代表长期常态。

[修前 449 分钟](before/signals/short_one_min/review-390.png) · [修后 449 分钟](after/signals/short_one_min/review-390.png) · [450 分钟](after/signals/normal_min/review-390.png) · [225 分钟](after/signals/short_many_min/review-390.png) · [原记录](sleep/browser-after/3-225/details.png) · [明确不完整](sleep/browser-after/partial/review-390.png) · [覆盖未知](sleep/browser-after/unknown/review-390.png) · [疲劳优先](sleep/browser-after/fatigue/review-390.png)

修前少 1 分钟和少 225 分钟都要求先确认完整性。修后完整记录不因时长偏短提示缺段，显示本人参照并请结合自评和热身。无可用参照时不补通用阈值，主睡眠片段不代表整晚。19 对签发、6 对工作台、24 张截图，包含 3 晚和 4 晚、换源、无协议、晚到、自评及冲突。[睡眠复核](sleep/README.md) · [局部测试 54/54](sleep/green-final.txt)

## 验收范围

| 检查 | 结果和分母 |
|---|---|
| 用户提供的 4.19 包 | [302 个清单项和 59 个路径](checks/input.json)与指定包及本地基线对应，逐文件比 SHA-256 和 Git blob。4.19 的相等断言只用于复现。 |
| 同输入重放 | [每版 28 份训前、14 份周报、28 张手机首卡、13 次记录定位](checks/paired.txt)。15 组手机场景直接运行包内脚本，另 13 组复用脚本扩充样本。原包未提供的画面均为本地重建。独立签发保留自己的 ID。 |
| 最终回读 | [142 份本地签发](checks/projection.txt)从冻结事实重新计算，全文和引用与最终代码相同。不同临时库可能复用请求名或 ID，按目录和内容核对。 |
| pytest | [4,298/4,298 通过](checks/full-02/summary.json)，12 分片，收集和执行逐项一致，前后源码摘要相同。首轮任务[被中断](checks/interrupted.json)，未计入最终结果。专项测试包含在全量内。 |
| 静态和 Node | [Ruff 通过](checks/ruff.log)，[Node 16/16](checks/node.log)，[JS 语法、Python 编译、Git 空白检查](checks/script.log)通过。 |
| 4.19 回归 | [48 份合成签发](regression-signed/summary.json)、[15 例四布局和刷新](checks/training.log)、[14 例原组和定位](checks/review-browser.log)、[6 例正式生成、下载及历史](checks/generate.log)。[七类覆盖与 M01/M06](review.md) |
| 记录导航 | [25/25 路径、750/750 项](navigation/README.md)，70 个布局、69 次已有组焦点正确。首次完整 Chrome 缺系统库，改用 Chromium 159.0.8154.6 无头程序跑完。 |
| 跨版兼容 | [4.17、4.18、4.19 各 3 份](compat/verify.txt)，4.20 服务重开 279 次。18 对正文与原签名、引用、对象散列一致。旧新各 18 份下载，共 36/36 字节相同。3 对手机边框像素有轻微差异。 |
| 历史性能 | [周、月各 2 种规模](scale/summary.json)，4/4 达标，下载 124/124 一致。浏览器首次最慢 1.417 秒，后续 30 次各场景 p95 最高 0.378 秒，门槛为 3 秒与 1 秒。服务首次生成约 6.60 至 24.58 秒，仅记录，不设门槛。 |
| 模型和试用 | 以上核心产品路径均为本地合成样本，零模型调用。另有[两条受控解释路径](controlled/README.md)，进程内固定回复 2 次，外部请求 0。真实模型 0，真人 0，实体设备 0。各批复用输入，不能相加当作人数。 |

[首轮训前红测](checks/decision-red.log)含新字段缺失，不等于独立缺陷数量。[旧周报红测](weekly/pytest-419.txt)和[睡眠红测](sleep/red-current.txt)同理。[中间回归](checks/targeted.log)曾发现跨组误判重复以及“偏低”的表达遗漏，已修正并在全量复核。未回写任何旧报告，未使用生产数据。未遍历所有历史版本、全部浏览器或全部旧验收脚本。

文本日志中的用户目录以 $HOME 表示，工作区清单已隐去无关路径。合成签发件保留签发时的临时知识库路径，以便核对原始字节。下载原文、截图和核验结果保持不变。
