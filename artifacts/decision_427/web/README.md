# 报告页浏览器独立核验

可从[主线周报](new/baseline/week-390/first.png)、[月报分布](new/baseline/month-390/distribution.png)、[合计的四条原组](new/baseline/month-390/total4.png)和[下一份周报](new/eight/week-390-menu/first.png)顺序阅读。图片来自本地正式 Streamlit 应用。浏览器使用 Chromium 159.0.8154.6，无实体手机、Safari 或真实读屏器验证。未调用模型。

## 实测范围

- 两次独立运行各 53 个组合。其中 390×844 浅色 35 组、320×620 深色 150% 字号 9 组、1440×900 深色 9 组。窄屏还启用了系统的减少动效和降低透明度。宽度为 CSS 像素。
- 每版 11 组通过页面菜单生成并打开历史再刷新。其余 42 组在合成库中打开实际签发件并刷新。每次都下载，按当前库的签发 ID 回查原文字节。主线 B 还重开旧周、旧月报告并分别下载。页面只读阶段核对了原组、签发和分析等表的记录数以及冻结内容摘要。
- [矩阵](matrix.txt)逐行列出组合。[精简回执](receipts.json) 的 old 来自 21f2a018，new 来自修后。分别在 records 下查组合。boxes 记录首屏文字、字号和边界。dialogs 保留点击或键盘操作对应的可访问名称、原组 ID 和修订号，按 ID 可在同版 raw 中找到独立只读连接取出的次数、负荷、时刻及实例。菜单生成和官方签发接口分别核验，同输入的独立签发允许 ID 不同。
- 修前打开证据窗 105 次，修后 472 次。核对了右上关闭按钮、键盘 Escape、焦点返回和纵向位置。记录中的返回位移均为 0。页面脚本错误、整页横向溢出和首屏可见图表按钮小于 44×44 的记录均为 0。320 宽允许纵向滚动。旧版实测完成只说明问题已被检查。
- 重放期间更正了测试工具的手机和桌面菜单定位。月报重签让已签的练前回顾进入过期待核状态，随后走“重新核对本场”。单独保存练前输入焦点图以免覆盖月报首图。所有有关组合已重跑。

## 从训练者视角复查

| 任务 | 修前实际观察 | 修后点击和对照 |
| --- | --- | --- |
| U01 | [周报首层](old/baseline/week-390/first.png) 要扫完多行动作名才能找到第 4 组 | 首组多 1、第 4 组少 1，展开 9 个持平组共 11 个。[行动](new/baseline/week-390/action.png)先打开平板第 4 组 7、6 次。one_higher 最近 11→9，点击同期后由 5、11 和 9 算出两期中位数 8、9 |
| U02 | [月报](old/baseline/month-390/first.png)需要用户逐场加总 | 点击 5 个 32，逐一求和原组确认。末组为 6 次。切换动作后证据归于当下动作。历史再开、刷新后进训练，记录按钮实际[聚焦第 1 组](new/baseline/month-390-menu/landing.png)，未改写实绩 |
| U03 | 8、5 次都写各组单独记录，行动指向第 1 组 | [8 次](new/eight/week-390-menu/action.png)和[5 次](new/five/week-390-menu/action.png)均先显示 11/26 第 4 组 6 次，条件待核实。[早停](new/early/week-390-menu/action.png)只保留该组旧值，点标题另有首组。展开的两个来源 ID 分别匹配独立周月签发 |
| U05 | 同次数的余力增减首层相同 | [更轻松](new/plateau_easier/month-390/first.png)和[更吃力](new/plateau_harder_stable/month-390/first.png)可直接辨认。逐格核查 0、[下界](new/qualified/month-390/first.png)和 [RPE](new/rpe/month-390/first.png) |
| U06 | [旧弹窗](old/break/week-390/last.png)显示上次未填，原组明明有 11 次 | [新弹窗](new/break/week-390/last.png)逐端标明负荷及次数。新重量下升、平、降的行动不同。[断点](new/step/month-390/limit0.png)两端可查，另测换序的峰谷 |
| U09 | 对照保留密集场景的识别能力 | [117 组](new/incline_prior/month-390/first.png)和[两项重点](new/two_prior/month-390/first.png)分别逐项核对组表和各动作图点。胸背相反通过部位切换核验。浏览器禁用解压后可读行动及 [252 个原组入口](new/longtie/month-390-fallback/plain.png) |
| U10 | 保留原有无本期实绩时的本地阅读和下载 | 自由、首次、无记录、仅身体资料均通过正式历史入口打开和下载。先前版本专门回放见总报告 |

检查中另发现月表复述首层结论、无图例下划线像选中状态、签发来源逐组重复。修后分布表直接标示变化，选择仅由动作按钮表示，待跟进原组可单独展开。大字号下优先完整显示每一格的组位与余力，代价是纵向滚动距离变长。

## 重放

从目标代码检出目录运行。需要仓库开发依赖、Playwright、Chromium 和能显示中文的字体。CHROME 指向浏览器可执行文件，KIT 指向已解压的合成输入包。以下只使用新的临时目录。复测基线时，把 A 设置成新版验收脚本的绝对目录，并从 21f2a018 的独立检出目录设置 PYTHONPATH。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export ROOT="$PWD" NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
A="$PWD/artifacts/decision_427"
D=$(mktemp -d)
python "$A/issue.py" "$KIT/cases.json" "$D/issued"
python "$A/web/extra.py" "$D/issued"
for name in eight five early
do
  python "$A/follow/quick.py" "$KIT/cases.json" "$D/quick" "$name"
done
while read -r item
do
  case "$item" in
    eight:*|five:*|early:*) src="$D/quick" ;;
    *) src="$D/issued" ;;
  esac
  python "$A/web/browser.py" "$src" "$D/pages" "$item" || exit 1
done < "$A/web/matrix.txt"
```

本轮正式矩阵按独立库并行展开。新版 44 个非 B 组合在隔离源码副本上重放。最后修正密集场景的重复标题后又重跑了矩阵中涉及此图形的 incline_prior、opposed 两份月报，首层只列一次其他组的变化。B 的三个分支各保留此前已实测的三种宽度，以便与快捷录入交付的原组身份核对。collect.py 仅供整理两套回执，在隔离副本使用。目录参数下应有 old、signed、follow/old、follow/final 和 web/{old,final}。源码专项为 test_report_graph_interface_427.py、test_report_graph_interface_423.py、test_report_graphs_422.py 和 test_report_highlights_425.py，共 17 项通过。

最后合并「暂无同期对照」标题后，重跑了换重的三种宽度、gap、flatfour 和跨年后蹲。重跑的换重材料从 rc-signed 与 web/rc 汇入。不同轮次独立签发，下载按各自签发编号核验。
