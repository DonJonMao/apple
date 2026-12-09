# 产品入口 Chromium 验收

同一位合成用户从「复盘」签发 11 月 29 日周报和 11 月 30 日月报，再在记录 12 月 1 日恢复原顺序的上斜推后，通过「训练」打开 12 月 2 日胸部计划。两个报告的下载均和数据库中冻结的 UTF-8 字节逐字节一致。两种宽度都从页面打开报告原组和获准原文，也在练前工作台展开实际原组及原文。训练工作台完成并保存实际工作组时模型调用为零，原期周报重开并下载时模型调用为零。背部对照包含同样的胸部历史和 12 月 1 日实绩。计划改为练背后，练前优先核对下拉。浏览器还通过切换动作卡验证了打开的原组和获准原文在工作台更新后保持展开。

| 证据 | 内容 |
| --- | --- |
| [受控模型回执](controlled.json) | 两个视口的签发、回查、下载散列、训练保存、重开计时，以及 HTTP 调用和供给片段的身份及散列。另存[初次运行的计时](controlled-initial-summary.json) |
| [受控周报](controlled-week.md)、[受控月报](controlled-month.md)、[受控练前](controlled-pretraining.txt) | 网页实际签发和下载的文本，供核对产品呈现和冻结合约 |
| [替代月度轨迹](controlled-turning-month.json) | 月内平板卧推 9→12→10→9，能打开月中峰值和末段回落所属的原组 |
| [基线签发重放](legacy.json) | 固定基线签发的旧周报、月报及已锁定的练前回顾在升级应用双宽打开。旧 Markdown 字节一致，原组与回顾身份一致，台账未变化 |
| [失败降级](failures.json) | 实际浏览器中的撤销同意、非法 JSON、陌生引用、超时和连接断开。基础周报可下载，重开无推理 |
| [既有入口回归](legacy-regressions.json) | 原 F1–F4 脚本与器械 A/B、B/A、协议控制实际输出 |
| [真实模型首次运行](real-first.json) | 1440 px 的三个正常入口各发出一次 Qwen3 本地推理。均按 90 秒设置超时，记录实际端到端耗时。周报和月报仍可下载，练前先出现事实。真实语义输出未取得 |
| [最终产品真实模型回执](real-final.json) | 1440 px 在精确产品提交上由 Qwen3.5 2B 返回三份真实响应，三份均未通过产品校验。周报和月报可实际下载。练前首事实 1.256 秒，明确的降级状态 71.968 秒。 |
| [最终真实周报降级](real-final-fallback-week.md)、[最终真实月报降级](real-final-fallback-month.md)、[最终真实练前降级](real-final-fallback-pretraining.txt) | 正式入口实际呈现的基础版 |
| [真实周报降级](real-first-fallback-week.md)、[真实月报降级](real-first-fallback-month.md)、[真实练前降级](real-first-fallback-pretraining.txt) | 对应真实首次运行的实际界面和基础报告 |

复跑用 `PYTHONPATH=src:.:tools:tests/training`，用现有 Chromium/Playwright 环境启动 `python tests/training/muscle_judgment_browser.py --baseline-root <基线工作树> --public-sources <获准的原文快照目录> --output <空目录>`。单独运行失败降级用 `--no-legacy --failure-only`。复盘转折夹具用 `--no-legacy --turning-month`。真实端点使用 `--real-endpoint`、`--real-model`、`--real-timeout` 以及现有模型密钥环境变量。授权在本轮的隔离资料库和浏览会话建立。出版资料版本与许可见[知识审计](../../../docs/muscle_judgment_sources.md)。
