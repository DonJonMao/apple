# 从签发到下一次训练

[打开离线对照](index.html) · [逐组核对结果](verification.json) · [核对程序](verify.py)

## 实际执行

主路径 10/10，额外休息对照 2/2。修前、修后各独立执行 12 条，按同名路径逐字节比对输入。工作台核对记录共 1,250 项，包含修前 558 项和修后 692 项，主要覆盖保存、签发、布局和点击边界。修前已复现的语义问题单独对照，不以这些检查代表修前达标。

| Chromium 159.0.8154.6 | 修前 | 修后 |
| --- | --- | --- |
| 实际提交的工作组 | 19 | 19 |
| 本周、下周和重开原文下载一致 | 60/60 | 60/60 |
| 点击录入后焦点与原始输入坐标一致 | 36/36 | 51/51 |
| 首组录入控件在 390×844 可完整看到 | 12/12 | 12/12 |
| 首组录入控件在 320×844 可完整看到 | 9/12 | 12/12 |
| 首组录入控件在 1440×900 可完整看到 | 12/12 | 12/12 |
| 390 宽、字号放大 150% | 12/12 需向下滑动 | 12/12 需向下滑动 |
| 展开新增逐组面板 | 无该入口 | 72/72，核对 208 条原组引用 |
| 保留工作台截图 | 242 张 | 281 张 |

修后额外在 5 个只存首组的分支分别从桌面、320 宽和放大 150% 点击入口。15 次均定位预期组，计划修订不变。放大时需纵向滚动，未出现控件横向截断。离线页在 320、390、1440 三种宽度实测无水平滚动，906 个本地链接及锚点可解析。[查看分项记录](checks/offline.json)

## 用户做了什么

这批工作台样本按 4.21 任务书重建。每条路径都从新的临时 SQLite 开始。测试在上海时区推进合成时钟，使用正式工作台、训练服务与本地事实。未导入私人记录，未请求模型。浏览器只访问本机回环地址。

11 月 29 日 23:59:59，在周报页点击“生成当前周期复盘”，下载、重开，再次下载。12 月 5 日 17:00 服务创建同一人的训练，17:01 更新相应目标组，17:05 填写不疲劳、无相关不适。17:10 从本次训练点“继续训练”，打开练前回顾。对比页面和签发件，展开原组，再点首组录入，检查焦点所在输入框的组 UUID、动作实例、组号、负荷口径和计划修订。

首组在 17:14 明确保存。快捷完成只写结束时刻，随后通过“更多 → 组的详细记录 → 时间、特殊组和补充信息”填写合成实绩开始时刻 17:13:20，并点“保存字段更正”。重开已锁定的回顾，点下一组。仅存首组的分支到此停止填写。另一分支独立重建输入，再明确保存 17:17:20 至 17:18 的重点组。未填组保留草稿，结束训练不计其完成量。

12 月 5 日 17:22 结束。12 月 6 日 12:00 生成另一份周报，重新取回首周下载。12 月 8 日按相同计划另开一场，17:10 读取新回顾并再点首组。一次训练仅允许一份练前签发。对照程序检查旧回顾、关锁事件、新会话身份、原始工作组、修订、后续问题和新签发来源。

## 独立预期

| 任务 | 只存首组 | 再存重点组 |
| --- | --- | --- |
| third | 第 1 组 60 kg 做 10 次。第 2 组仍待观察，只有第 3 组计划 55 kg | 第 2 组 60 kg 从 8 到 10 次，继续观察能否保持 |
| two | 第 1 组同上，第 2、3 组计划分别是 55、50 kg | 第 2 组 55 kg 做 10 次另记，不能替旧 60 kg 作答 |
| gap | 首组目标 11–13 次，记录了 10 次。第 2 组问题保留 | 第 2 组 60 kg 做 10 次，新增手记休息，仍有条件限制 |
| opposed | 平板 60 kg 做 8 次，余力 3。上斜余力曾降至 0，暂无新值 | 上斜每只 20 kg 做 8 次，余力改为 2。次数未变，执行条件不同 |
| drop | 平板 65 kg 做 9 次另记。上斜是否回升仍未知 | 另一独立输入中，平板 65 kg 做 11 次。上斜每只 20 kg 从 8 到 10 次，关注能否保持 |

两条额外对照在 [third](rest/after/third-both/next/report.md) 与 [drop](rest/after/drop-both/next/report.md) 的第二次保存中加一条手记休息。手记为秒表 185 秒，历史未手记。两组相邻时刻相隔 200 秒，协议约定是 180 秒。这三项必须在核对中分开。手记缺失时不补入 180 或 200。仅存首组的输入文件仍列出待查组的预设值，实际执行由 `branch` 决定。未填组核验依据为保存事件、组表散列和周报实绩。

## 原始资料

每个分支均可逐步核对。

- `inputs.json`、`prior/` 和 `next/` 保存输入、签发与周报原文、工作台截图、真实下载及重开回执。
- `review.txt`、`issue.json.gz`、`return.txt`、`return.json.gz` 分别是两次训练的可见文字与签发事件。压缩包解开后为 JSON。
- `receipt.json` 和 `geometry.json` 保存浏览器版本、控件位置、焦点、事件、数据库状态和断言结果。`first-quick.json`、`first-actual.json` 分别保留快捷完成和明确更正时间后的原组。补重点组时另有 `later-*`。
- 候选的 `review-groups.json`、`return-groups.json` 为逐组展开实录，包含每一组原 UUID、修订及可见文字。逐组查看不改写数据库。
- [第三组换重](checks/third-disclosure.png) 与 [上斜待查](checks/drop-disclosure.png) 记录开发中发现的一次额外失败。早期候选的多组详情展开后即自行合上。组件按动作实例和组位区分展开项后，用正式页面重新逐项点击并复核原组。两张失败截图单独保留，未当成 4.20 基线。

## 复现

仅查存档时运行 `python artifacts/decision_421/flow/verify.py`。加 `--write` 可重建核对表。`build_page.py` 可用同目录证据重建网页。两者只使用标准库。

重走路径需要项目 Python 环境、Playwright 与 Chromium。以下命令从代码仓库根目录执行。临时输出使用新目录，避免改写旧签发件。使用当前验收脚本分别载入基线产品和候选产品。

```bash
root="$PWD"
scratch="$(mktemp -d)"
mkdir "$scratch/base"
git archive fe4825816a46fd01ffdaa643094e34c6ca04ae98 | tar -x -C "$scratch/base"
export NO_PROXY=127.0.0.1,localhost
for phase in before after; do
    code="$root"
    flags=()
    if test "$phase" = before; then
        code="$scratch/base"
        flags+=(--baseline)
    fi
    export PYTHONPATH="$code/src:$root:$root/tools:$root/tests/training"
    python tests/training/flow_421_browser.py --checkout "$code" "${flags[@]}" --output "$scratch/$phase"
    python tests/training/flow_421_browser.py --checkout "$code" "${flags[@]}" --output "$scratch/rest/$phase" --cases third drop --branches both --extra-rest
done
cp artifacts/decision_421/flow/{verify.py,build_page.py,README.md} "$scratch"
python "$scratch/verify.py" --write
python "$scratch/build_page.py"
```

重建会生成新的会话 ID、组 UUID 和签发 ID。核对程序以每次独立运行的真实 ID 检查来源和对应关系，分别在同一数据库内验证下载字节。

## 从实录发现的问题

1. [只填平板第 1 组的中间版本](checks/interim/after/third-first/next/generated.png) 已能看到第 2 组尚未回测，但下一步仍写“杠铃平板卧推，近期持平，暂无需要调整的表现依据，常规记录即可”。容易将第 1 组的持平理解为整个动作持平。[最终周报](after/third-first/next/report.md) 把实际观察局限在有新实绩的组。
2. [第 2 组有手记休息时的中间版本](checks/interim/after/gap-both/return.txt) 把旧基准的“8 次”列在往期跟进里。用户已记录 10 次，从这个位置看不出保存是否成功。[最终新场](after/gap-both/return.txt) 同时给出 11 月 25 日原参照和 12 月 5 日的新实绩。对照程序还检查两组原始 ID、修订、休息限制与旧判断未更新。
3. [同样升到 10 次的上斜](after/drop-both/next/report.md) 和 [实际休息仅本次手记的上斜](rest/after/drop-both/next/report.md) 使用不同的改判。两次都保留实绩，只有前者按现有可比规则减弱持续回落的判断。没有手记休息不代表已证实两次休息相同。
4. [平板换重后上斜待查的中间版本](checks/interim/order/drop-first/return-390.png) 在新场把“按计划先记录杠铃平板卧推第 1 组。轮到上斜哑铃卧推时再核对”放在首屏以下。[最终新场](after/drop-first/return-390.png) 把该句首行从距顶部 939 像素提前至 346 像素，出现在上斜关注项之前。[点击后](after/drop-first/return-record.png) 首组输入焦点 UUID 与[新场计划](after/drop-first/return-plan.json)里的平板 65 kg 第 1 组一致，上斜未被提前录入。单位下拉由[“单位未知”](checks/interim/order/A/record.png)改为“选单位”，未替用户选择实际单位。

这些中间版本未计入修前、修后的样本量。能在界面区分上述情况，不代表训练有效或建议已执行。没有真实模型、实体设备和真人盲读。
