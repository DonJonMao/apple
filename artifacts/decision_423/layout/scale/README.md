# 918 行数据表与大报告阅读

在[候选 06](../source.json)的独立合成月报库完成服务端规模回放后，取只读备份，另开本机浏览器。下面两条是交互检查，不进入 124 次重开性能分母。图片来自 Chromium 390 × 844。输入为规模脚本产生的 `month/targets.db` 和同名 JSON。库不随交付打包。

## 展开后能否找全

[首屏](current/first.png)显示 11 月共有 312 场、966 个已记录工作组。当前胸部图只列平板、上斜和夹胸，每项各 306 个，第 1 组共 918 条记录。其余 48 组未归入当前图。首屏总组数与图表记录数的范围不同，读者核数时容易混淆。

- [同一份旧签发的候选 05 回执](initial/candidate05.json)记载，数据表收起时浏览器已创建 918 行。用[候选 06 再开同一份](initial/reopened06.json)，收起状态为 0 行，展开后可读全部 918 行。两份回执指向同一签发，下载摘要和账本相同。
- [候选 06 独立签发的重开回执](current/receipt.json)同样先有图形和按钮，逐组表格尚未创建行。实点[逐组数据表与实记休息](current/opened.png)，逐行核对日期、时间、动作、组位、实际次数与余力，并把冻结图中的组 UUID、修订和动作实例对应到该签发的原始训练记录。[首行](current/rows.json)是 11 月 1 日 08:03 平板 8 次。[末行](current/bottom.png)是 11 月 30 日 14:58 夹胸 12 次。此处核对了全部行的文本及身份，未逐行点击 918 个弹层。
- 用空格收起、回车再展开，焦点均留在开关，全部单元格内容与首次一致，无重复行。[实际下载](current/download.md)与[签发原文](current/report.md)逐字节一致。重开前后 31 份签发、1 次分析及其余账本项均未变。

## 浏览器不能解压时

在另一份独立备份里，给 Chromium 初始化脚本设置 `DecompressionStream` 不可用，模拟缺少这一能力。此时[大图不可用提示](fallback/fallback.png)保留阅读和下载入口。实点[阅读签发原文与逐句依据](fallback/signed.png)，正文的判断与行动仍与冻结值一致。[下载原件](fallback/download.md)与同份签发一致，[账本复核](fallback/receipt.json)未见分析或模型调用增加。此项只模拟单个浏览器能力的缺失，旧版 Safari 和实际 iOS 设备未测。

## 复测方式

在候选产品根目录，用已装项目依赖的测试环境。CHROME 指向 Chromium，可从规模回放日志首行取得当次临时目录，设为 SCALE。两个脚本会先检查合成标记，再复制到新的临时目录。OUT 取新的输出目录。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
proof="$PWD/artifacts/decision_423/layout/scale"
OUT="$(mktemp -d)"
python -B "$proof/table.py" "$SCALE/month/targets.db" "$OUT/current"
python -B "$proof/fallback.py" "$SCALE/month/targets.db" "$OUT/fallback"
```
