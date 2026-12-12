# 训练前回顾补测 · 双器械、双节奏与中途换重

2026 年 12 月 12 日，双器械及协议修订后的正式入口重新运行。源代码工作区基于 39379cd，包含未提交修改。全程使用独立临时合成库和 Chromium 159.0.8154.6，模拟时钟，真实模型调用 0 次。以下复跑与主证据中同名场景有重合，不重复计数。

## 结果

- [器械及协议原回执](equipment_review_browser/browser-results.json) 中的 16 项均通过。只有 A、只有 B、两器械、同器械两节奏各在 AB 和 BA 顺序、390×844 和 1440×844 两种视口核验。保留每项原组 ID、修订、配对睡眠与来源修订。A 的 8→10 和 B 的 12→9 均可见，动作只计 1 个，A 与 B 卡采纳的可比原组集合没有重合。仅一侧有记录时，另一侧仍可展开异条件历史。另有 1 次真实工作组提交 61 kg × 9 后结束训练且原回顾保持冻结。
- [换重与重开回执](reopen-after/receipt.json) 的 4 例均通过。没有旧报告时 [60→65→60 kg](reopen-after/interruption/reopen-390.png) 不越过 65 kg 比较。再加一场 60 kg 后，[仅以相邻的 11→9 比较](reopen-after/new-pair/reopen-1440.png)。有月报时，[中途 65 kg × 5](reopen-after/with-prior/reopen-390.png) 阻断 8→10→11。对照组[仍保留 8→10](reopen-after/follow/reopen-390.png)。4 例分别在 390×844、1440×900 重载，每次均保持同一 ID、同屏宽原文和单次签发内容。点击进入本场到本地回顾就绪 1.008–1.158 秒，8 次页面重载到原签发就绪 0.746–0.999 秒。未测实体设备、真人阅读或真实模型表现。
- [核对摘要](summary.json) 可在本目录执行 `python verify.py` 再生成，含双器械逐例原组引用、重开时长和 10 张截图摘要核对结果。关键源文件在运行前后校验一致，见 source-sha256.txt 与 source-check.log。

## 从项目根目录复跑

使用项目 Python 环境、Playwright 及本地 Chromium。E 指向本说明所在绝对目录，OUT 指向一个新输出目录，CHROME 指向浏览器可执行文件。器械测试使用 Playwright 已安装的 Chromium。允许未提交工作区的参数只处理 Git 工作区状态，不改变业务断言。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tests/training"
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
python tests/training/equipment_review_browser.py --allow-dirty --app-root "$PWD" --output "$OUT/equipment_review_browser"
python "$E/reopen.py" --output "$OUT/reopen-after" --chromium "$CHROME"
cp "$E/verify.py" "$OUT/"
python "$OUT/verify.py" > "$OUT/summary.json"
```
