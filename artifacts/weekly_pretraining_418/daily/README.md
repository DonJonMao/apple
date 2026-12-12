# 训练前回顾的方向、问题接续与迟到解释

本目录只含合成记录。服务用两个独立的临时工作区执行相同的构造步骤。浏览器另建三份合成库，在真实 Streamlit 工作台用 Chromium 测试，替换时钟、合成知识库环境与内存答复。每次签发的 ID、文件哈希及耗时只在各自回执范围内核对。

## 阅读对照

| 样本 | 4.17 | 4.18 |
|---|---|---|
| rise 与 fall | 部位只提供 concordant，一致性相同 | 「3 项动作都提高」与「3 项动作都回落」分别附 10、11、12 次和 9、8、7 次 |
| mixed 与 partial | 需逐条查轨迹 | 前者先查回落的上斜。后者补回上斜后夹胸的前序也变了，只保留平板一项可比 |
| m01 | 没有签过周期报告，严格条件不足 | 展示 12、10、8 次原实绩并提示确认执行条件 |
| initial 到 refresh、state、plan | 同场再次签发后平板从已回升变成待观察 | 本场继续核对原问题。60 kg 下 8→10 不变，补录疲劳和相关不适后先处理当天状态，65 kg 另记 |
| 等待解释 | 正式回顾尚未签发 | 先签本地事实，允许继续输入。可选解释留在当前会话，不能新增数字候选 |
| 首组已开始 | 保留既有锁定规则 | 新版首组已保存，晚到答复不出现，原签发只有一份 |

打开 `service/before/summary.json` 和 `service/after/summary.json` 查看各 12 个样本。每个 `*.json.gz` 解压后即为正式账本中签发事件的 result_json 原始字节。升级后对旧锁定会话和未开练会话各重开一次，旧原件 SHA-256 与事件数量保持不变，状态分别为 locked 和 stale，详见 `service/receipt.json`。

同一任务先用 60 kg、再用 65 kg、又回 60 kg，不会把前后两条当作相邻同条件实绩。在 60 kg 下再练一次方能形成新的相邻对。若另一种重量已经单独签发、原组身份与修订都仍相符，则可追溯两端记录，明示中途换过条件，仅描述实绩。计划明确分开的不同器械或节奏实例各有自身轨迹。测试还包括同一动作第 1 与第 3 个工作组、无计划、同日多场、同刻冲突和目标归属更正。

## 浏览器与时间

`browser/receipt.json` 保存 390×844 和 1440×900 的页面文字、位置、控件与哈希。before、attached、locked 分别保存旧版、新版说明到达、新版首组后拒绝迟到结果的等待与完成画面。attached 另有一次展开说明后的画面。

本次 attached 点击打开会话到事实可读为 1.114 秒，放行受控回答后约 0.566 秒显示解释，连同人为等待共 3.148 秒。390 宽页面主句约在 380–461 像素，行动约在 468–515 像素，「记录本组」约在 604–648 像素，点击会跳到对应的实绩输入。输入的 16 kg、6 次、RIR 2 在回答后保留。locked 事实可读为 1.123 秒，放行后约 0.153 秒确认拒绝。单次测量受机器负载及脚本影响，不作为耗时门槛。

三场浏览器各用一次内存答复，无外部模型调用。真实首答、失败修复后的真实答复、完整模型矩阵、实体设备和授权读者盲测均未验证。附加说明依赖会话内存，重开以签发时的本地事实为准。

## 复核

直接执行 `python verify.py` 可用标准库核对 24 份签发原文、两条重开回执与浏览器两种宽度的 12 张主截图。运行下列命令须在仓库根目录，BASE 指向保留的 4.17 源码副本，BROWSER 指向本地 Chromium 可执行文件，OUT 指向新的输出目录。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools"
python tools/pretraining_replay.py --baseline "$BASE" --output "$OUT/service"
python tests/training/pretraining_explanation_browser.py --baseline "$BASE" --chromium "$BROWSER" --output "$OUT/browser"
pytest -q tests/integration/test_daily_reading_418.py tests/integration/test_observation_followup_index.py
pytest -q tests/integration/test_v171_equipment_review.py
```

`tests/baseline.log` 在 4.17 副本运行同一批 34 项新增用例，34 项失败，部分原因为尚无新版字段或接口，不能视作 34 个独立产品缺陷。`tests/green.log` 为 34 项通过。修复后包含原索引兼容的 39 项见 `tests/final.log`。器械、换重、方向等交叉复验见 `tests/conditions-final.log`。这些集合有重叠。名称带 red 的文件记录各增量阶段的失败，完整全库结果另见总验收。
