# F4 标准 ZIP 与 B1 稀疏个人参考

本目录只包含合成验收、公开软件身份及界面回执。标准 ZIP、SQLite、运行日志及固定时钟保存在独立的 `healthzip-final-repair-validation-20261201/sleep-zip/`，未读取日常健康数据库、用户 PDF 或模型凭据。所有 pytest 和产品进程的 cwd 均为该验证目录下的 `isolated/`。

## 旧行为与修复

`before.xml` 保留修改前的 **3 项预期失败、1 项原正确行为**：标准 Apple XML 正常导入、普通睡眠控件明确保存后，周报和月报均找不到主睡眠组；300/500 分钟两晚参考的 Q1/中位数/Q3 已正确计算为 350/400/450，但正文误称 340 分钟短于两次参考。350 分钟位于闭四分位范围的原行为通过。

现有 `analysis_run` 既用于冻结分析，也用于其他保存，并且一份分析可含多晚、仅选其中一晚为主睡眠；最新分析偏好不能表达每晚确认、替换和撤回。因此追加最小 `sleep_main_selection` 寄存表，只在明确保存主睡眠时写入分析引用、归属日、时区、来源修订、真实保存时刻和声明版本。泛用 persist、浏览、草稿、无主睡眠的保存不升级为报告输入。逐晚取截止前按精确保存时间生效的一版；替换来源与撤回不回退到旧版，不影响其他晚。源原始记录从不补写私有声明。

报告复用 `selected_sleep_metrics` 的源修订、边界和重叠校验；同源区间并集扣除明确清醒。普通确认只确认片段身份，420 分钟保持片段，不进入完整夜分母、支持或反例。恰同源、同版本、同边界的原来源完整性声明保留其原等级。原观测可见时刻与人工确认时刻分列，冻结明细保留真实版本；紧凑阅读只带轻量状态。

真实浏览器第三轮另发现：预览缓存停在 18:05，18:10 保存后再点生成仍冻结旧 cutoff。`browser-3/failure-visible.txt` 与 `cached-preview-before.xml` 保留该软件红灯。显式新生成改取按钮当次时钟；周/月 UI 正向回归同时检查 pending 后不会再次提交。`cached-preview-after.xml` 为通过回执。

`save-order-before.xml` 保留自主换序复核发现的另一红灯：18:12 确认先落库，另一浏览器的 18:11 保存稍后落库时，旧实现按插入序号选错版本。修后按精确 saved_at 排序，序号仅用于同一时刻排序，旧截止仍可重放。

## 新入口结果

`browser-final/receipt.json` 记录实际 `file_uploader.set_input_files` → 原流式导入按钮 → 18:05 后台旧周报及下载 → 18:10 身体睡眠页确认保存 → 刷新 → 18:11 新周报（1440）和全新浏览器月报（390）→ 点击冻结原组及睡眠来源 → 实际下载。页面与下载包含：

- “事后确认的主睡眠片段：所选主睡眠记录到 420 分钟，整夜时长未知（用户声明）”。
- “事后确认；保存于 2026-11-17 18:10”。
- 同源前 24 小时总量 450 分钟；14:00 的 30 分钟片段没有并入主睡眠。
- 冻结上斜史密斯原第 1 组：单边 30 kg × 10 次、RIR 2；完整夜贡献 0，支持/反例 0。
- 原 18:05 报告下载及已有签发建议的原行字节保持不变。

`tests/integration/test_final_sleep_zip.py` 另覆盖：不选主睡眠不猜最长、浏览或泛 persist 不生效、两晚保存不互相覆盖、重复保存一次、换源不拼接、工作区/时区分离、追加源修订失效并给出重新确认原因、撤回人话不误催确认、旧截止、完整对照夜与原分组中位数不变、原来源完整等级保留、报告缓存版本及原建议输入不受事后声明改写。`tests/science/test_final_sparse_sleep_reference.py` 明确验证 Q1、覆盖、短于 1/2、350 闭边界、0/1 夜不编四分位数，并独立换成 250/550、当前 310 得到 Q1=325。

`browser-1` 的失败来自 Playwright 点中了被 Streamlit 标签覆盖的 switch input，改点真实可见标签后重跑；`browser-2` 是第一次 pandas 惰性导入被重跑中断，验收 wrapper 预先完整导入依赖后重跑。两者不计作产品通过证据。`browser-4` 首次完整通过；`browser-final` 增加旧建议字节回执和实际详情截图。最终交付源码的统一重跑目录由总验收文档引用。

## 最短复测

从 `isolated/` 运行，所有输出使用新路径：

```bash
PYTHONPATH=src:. /home/sn_maozhifang/apple/.venv/bin/python -m pytest -q \
  tests/integration/test_final_sleep_zip.py \
  tests/science/test_final_sparse_sleep_reference.py
LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu \
PYTHONPATH=src:. /home/sn_maozhifang/apple/.venv/bin/python -m tools.final_sleep_zip_browser \
  --output /tmp/healthzip-f4-new \
  --temp-root /home/sn_maozhifang/healthzip-final-repair-validation-20261201/sleep-zip \
  --browser-executable /home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux-arm64/chrome-headless-shell
```

合成回归只验证软件语义，不验证来源完整性声明的真实人体准确度，也不产生个人因果或训练处方权限。
