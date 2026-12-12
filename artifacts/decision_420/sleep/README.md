# 睡眠时长和完整性

同一人的主睡眠记录为 449 分钟，此前 3 晚中位数 450 分钟。

> 修前　你自评不疲劳，先确认记录是否完整，留意热身感受。

> 修后　你自评不疲劳，结合热身感受核对安排。单晚不能判断恢复。

[修前首卡](browser-before/3-449/review-390.png) · [修后首卡](browser-after/3-449/review-390.png) · [点开原记录与本人基线](browser-after/3-449/details.png) · [签发件](browser-after/3-449/review.json.gz)

## 逐个体验工作台

| 合成输入 | 原首卡 | 修后首卡 | 展开依据 | 用户能作出的判断 |
|---|---|---|---|---|
| 完整 449 分钟 | [原图](browser-before/3-449/review-390.png) | [新图](browser-after/3-449/review-390.png) | [日期和记录](browser-after/3-449/details.png) | 差 1 分钟，无需据此怀疑缺段。 |
| 完整 225 分钟 | [原图](browser-before/3-225/review-390.png) | [新图](browser-after/3-225/review-390.png) | [日期和记录](browser-after/3-225/details.png) | 能读到 3 小时 45 分、近期 7 小时 30 分和当下自评，热身时再核对安排。 |
| 来源明确标记不完整 | [原图](browser-before/partial/review-390.png) | [新图](browser-after/partial/review-390.png) | [片段](browser-after/partial/details.png) | 本晚记录 3 小时 45 分，先核对时段。 |
| 来源未声明是否完整 | [原图](browser-before/unknown/review-390.png) | [新图](browser-after/unknown/review-390.png) | [完整性未知](browser-after/unknown/details.png) | 整夜时长未知，不能直接与整晚比较。 |
| 没有协议 | [原图](browser-before/protocol/review-390.png) | [新图](browser-after/protocol/review-390.png) | [协议未记录](browser-after/protocol/details.png) | 本次读数保留，个人基线无法匹配。 |
| 明显疲劳 | [原图](browser-before/fatigue/review-390.png) | [新图](browser-after/fatigue/review-390.png) | [睡眠记录](browser-after/fatigue/details.png) | 先处理疲劳，绿色首选操作变成「核对今日状态」。 |

目视逐张检查了上表修后的首卡和详情。390 × 844 下，完整睡眠样本的计划下限、身体条件、操作和改判条件均在首屏。展开「其他动作、状态与依据」后需向下滚动，进入「训练前身体记录」可点「原记录与范围」。详情保留原单位分钟，首卡换算为小时和分钟。源设备是否准确记录了整晚睡眠，产品无法独立验证。

## 核对结果

- [ZIP 对照](matched.json)逐份读取用户包中的 5 份睡眠签发件。与本地 355e8f2f 的重放相比，截止点、时区、计划项、睡眠基线和去除动作实例 ID 的首卡字段均一致。每个库分别创建动作和签发，原 ID 和本地 ID 各自保留。本地批量重放按项目夹具复用请求名 `synthetic-handoff`，不同临时库可生成同一签发 ID。应按目录、样本名和文件内容核对。
- [修前 19 份](before/receipt.json)和[修后 19 份](after/receipt.json)逐对核对输入和签发。每种历史长度下，449、450、225 分钟的训练动作和复核条件一致。另测来源变更、协议缺失、晚到、仅日期精度、缺本晚、未标主睡眠、多来源冲突、明显疲劳、不适和状态未知。[离线复核通过](verified.txt)。
- 工作台复跑了其中 6 种输入，每组各 2 张修前和 2 张修后图，共 24 张。使用 Chromium 159.0.8154.6 的 390 × 844 视口。展开证据前后，训练事件计数、在练场次、计划、动作和各组实际记录、签发内容均未变化。[示例回执](browser-after/3-225/receipt.json)。
- 新增 22 项 pytest 在原版上 [9 通过、13 失败](red-current.txt)，其中含原版没有新增投影字段的检查。手工确认睡眠片段也可能没有整夜覆盖证据，[修正中复现了误判](confirmation-before.txt)。新版本连同已有睡眠和首组锁定测试共 [54/54 通过](green-final.txt)，[Ruff 检查 9 个文件和 Node 语法检查通过](static.txt)。这些测试含重复场景，不能相加当作独立用户数。
- 本页测试均为合成数据。真人试用、真机、受控模型和真实模型调用均为 0。桌面、窄屏、大字号与完整录入流程另见总体验收。

## 重放

离线核对只需要 Python 标准库。第一行检查本目录的全部正式签发与界面回执，第二行从仓库根目录直接读取原始 ZIP。

```bash
python artifacts/decision_420/sleep/verify.py
python artifacts/decision_420/sleep/crosscheck.py HealthZIP_419_Replay.zip
```

生成新一批时在仓库根目录启用项目虚拟环境，准备好本机 Playwright Chromium 及依赖。冻结基线只读解出到新临时目录，保留本目录所有输出。脚本用项目测试夹具在独立临时库构造输入，时区为上海。11 月 16、21、25 日三个动作各做 12、10、8 次，四次版本加 11 月 10 日并依次做 12、11、10、8 次。各次自报余力 2。12 月 5 日 17:00 开场、17:05 填状态、17:10 签发。各样本变化量见回执的 `inputs` 和 `tests/integration/test_pretraining_sleep_420.py`。

```bash
proof="$PWD/artifacts/decision_420/sleep"
out="$(mktemp -d)"
mkdir "$out/base"
git archive 355e8f2f | tar -x -C "$out/base"
for key in $(compgen -v | grep '^HEALTHZIP_'); do unset "$key"; done
export PYTHONPATH="$out/base/src:$PWD:$PWD/tools:$PWD/tests/training"
python "$proof/replay.py" "$out/before"
python "$proof/browser.py" "$out/browser-before" --before
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python "$proof/replay.py" "$out/after"
python "$proof/browser.py" "$out/browser-after"
cp "$proof/verify.py" "$out"
python "$out/verify.py"
python -m pytest -q --tb=short tests/integration/test_pretraining_sleep_420.py \
  tests/integration/test_pretraining_reading_419.py::test_sleep_is_context_with_its_own_coverage_and_units \
  tests/training/test_v171_phase4_review_binding.py tests/integration/test_final_sleep_zip.py
```
