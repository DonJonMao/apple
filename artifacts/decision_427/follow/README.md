# 从一次快捷记录到下一次复盘

## 核对范围

- [修前预期](expect.md)与附件输入的[修前](replay-before.json)、[修后](replay-after.json)实测，对应 8 种开始时刻与次数组合，加上只完成首组的情境。键依次为历史组有无开始时刻、本次组有无开始时刻、第 4 组次数。
- [独立合成数据](../../../tests/followup_fixture_427.py)改为 3 个平板工作组、不同日期、倒数两场末组 8 和 7 次、手填 165 秒。20 条服务历史见[基线](extra-before.json)与[候选](extra-after.json)。各条含签发 ID、截止时刻、原文摘要、旧件重开摘要值、原组及修订、读取资格和数据库原值。
- 每个浏览器流程均有一份独立数据库。用 390 × 844 桌面 Chromium 模拟手机，点击继续训练，在练前按钮落到平板第 1 个工作组，填入本组并点完成，逐组核验，再点结束和确认。旧回顾锁定且不变。工作台截图的“仅存于本机”发生在提交前，核验依据为点击后独立只读数据库连接及后续周报读取。同库签发原件通过 ID 和字节比对，跨库 UUID 不相等。
- [交叉校验](downloads.json)包含原周、原月和下一周下载内容的 SHA-256。菜单侧另核验新周报生成、重开及刷新三次下载相同，旧周、月原件未被读写过程替换。证据库仅用合成输入和本地事实，不涉及真人使用、实体 iPhone、Safari 或真实模型评估。

| 实录 | 基线落点与录入 | 候选落点与录入 | 核对 |
|---|---|---|---|
| 第 4 组 8 次 | [首组](browser/before/eight/focus.png) · [末组](browser/before/eight/input-4.png) · [读回](browser/before/eight/quick.json) | [首组](browser/after/eight/focus.png) · [末组](browser/after/eight/input-4.png) · [读回](browser/after/eight/quick.json) | 显示 11/26 的 6 与 12/05 的 8，单次结果不能确认恢复 |
| 第 4 组 5 次 | [末组](browser/before/five/input-4.png) · [结束](browser/before/five/finish.png) · [读回](browser/before/five/quick.json) | [末组](browser/after/five/input-4.png) · [结束](browser/after/five/finish.png) · [读回](browser/after/five/quick.json) | 显示 6 与 5，后续关注次数偏低是否重复 |
| 仅第 1 组 | [首组](browser/before/early/input-1.png) · [结束](browser/before/early/finish.png) · [读回](browser/before/early/quick.json) | [首组](browser/after/early/input-1.png) · [结束](browser/after/early/finish.png) · [读回](browser/after/early/quick.json) | 只计一组。第 4 组无新实绩，另两动作未记录，无需补练 |

## 复现与判定

| 检查 | 基线实测与根因 | 候选复核 |
|---|---|---|
| 两端均缺组开始时刻 | 把两边空值相等视为已知相等。附件 6 到 5 产生下降，独立历史 7 到 6 计算出 −1 | 拦住严格差值，仍显示先前和本次实记。若两场分别只有一个工作组且没有中止、冲突的其他组，独立的单组证据可保留次数事实 |
| 一端缺组开始时刻 | 值可追溯但首层只说各组单列，下一步指向首组，且混淆顺序变更和顺序未知 | 六个有缺项的排列分别说明上次、本次或两次均缺，保留实际休息来源和约定，不借结束时刻补开始时刻 |
| 两端均有时刻 | 原有次数比较成立，上次实际休息仍为空 | 保留多 2、少 1 的事实，手记 180 秒和上次未填并列。实际休息不足以更新同条件判断 |
| 未签、单签、先周或先月 | 既有基础比较可用，但只能查最近单一签发 | `none` 无旧问题，`week` 和 `month` 各回查对应一份。两种顺序均有两来源，新组只计一次。多个不同问题保留分项证据 |
| 跨空周 | 空周消息覆盖先前真正关注的组 | `gap` 在 12/06 另签空周，仍从 11/27 原值 7 核至 12/12 的 8，保留旧焦点和空周两份来源 |
| 数字、重量和开始时刻订正 | 原签与比对版本分开。重量改动使原组移到另一条轨迹，原有回执遗漏新修订 | `number` 显示原签 7 次、订正 8 次、新实绩 9 次。`load` 原组改为 65 kg，保存两版且不与新 60 kg 直比。`time` 删除开始时刻时原判断失效 |
| 签发前旧训练补录 | 既有排除规则有效 | `before_anchor`、`before_signature` 仅归历史。在本周内发生的那场仍可作为本周实际记录，跟进无新组 |
| 下次练前 | 练前按组开始时刻查询位置，快捷组返回空，旧周报保存的动作位置为 0，二者不等导致实记回执丢失 | 只在原组 ID、修订、记录值、实例及其余条件相同的前提下显示回执。组开始时的位置仍未知。新修订或已知位置不符时拒绝该回执 |

开发过程发现过一个额外冲突。历史组也缺时刻时，较早周报关注首组，较近月报关注末组。把两份关注无差别合并会让首层重新落到首组。现沿用业务时间与资料可见性选定的签发，在其明确指向一个组时优先回答该问题，保留同题签发来源。最终附件重放 9 项及独立 20 条均由 `collect.py` 复核。

## 重放

在产品仓库根目录设置 `KIT` 为已解压的原附件目录，`CHROME` 为已有 Chromium 可执行文件。使用项目 Python 环境和本地可用的中文字体。以下为同一版本的生成命令。跨版本可在两个独立源码目录运行，确保 `PYTHONPATH` 首位始终为本次被测的 `src`。基线没有新增测试夹具，运行 `compare.py` 时在该位置之后加入候选仓库根目录，旧版本产品仍取自基线。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export ROOT="$PWD" NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
out=$(mktemp -d)
d="$PWD/artifacts/decision_427"
python "$KIT/replay.py" "$out/replay-after.json" --group follow
python "$d/follow/compare.py" "$out/extra-after.json"
for branch in eight five early
do
    python "$d/follow/quick.py" "$KIT/cases.json" "$out/record" "$branch"
done
python "$d/web/browser.py" "$out/record" "$out/menu" eight:390:week:menu five:390:week:menu early:390:week:menu
python -m pytest -q tests/integration/test_followup_427.py --tb=short
```

`collect.py` 以汇总目录、旧录入、新录入、旧菜单、新菜单五个路径为位置参数。汇总目录中放两版 `replay-before.json`、`replay-after.json`、`extra-before.json`、`extra-after.json`。它从临时菜单签发库再次独立查验每组原值、修订和原周月签发，验证下载，拷贝有限的 JSON 和截图，数据库不进入交付。

最初 17 条服务回归在基线有 13 条失败、4 条原有对照成立。后续补充空周、下一次练前、回执资格和单组证据共 4 条。候选最终独立运行 [21 条测试](../../../tests/integration/test_followup_427.py) 通过。另对受末次焦点选择影响的报告、执行历史和月报跟进 3 个既有文件复跑 59 条通过。全量结果以总验收记录为准。
