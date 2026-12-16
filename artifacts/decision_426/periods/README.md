# 月报方向、换序与周报跟进

从两个独立检出分别写入相同的 [24 组合成输入](inputs/)，每版签发 24 份月报和 12 份周报。每份签发保存原文、摘要、生成耗时和下载摘要值。同目录 `raw.json` 由另一 SQLite 只读连接取得，比较所在库中的原组 UUID、次数和修订。不同库的 UUID 独立生成。

| 核验 | 原版 | 修正版 | 正常与邻近样本 |
| --- | --- | --- | --- |
| R05 两组方向 | [首屏](web-old/both_up/month-390/first.png)与[月报](before/both_up/month.md)表述不一致。首组 7→8→9、次组缺→6→7，原下载仍判组位分化 | [手机](web-final/both_up/month-390/first.png)和[月报](after/both_up/month.md)说明两组最近各多做一次，分开交代连续次数和记录覆盖 | [一增一减](after/opposite/month.md)保留分化。[两组一起回落](after/both_down/month.md)及[同向回升仍低于峰值](after/unequal/month.md)分别表达。另测无明确部位、仅一场、持平和不同增量 |
| R08 相同首末值 | 11/07 换序后 [A](web-old/peak/month-390/first.png) 与 [B](web-old/valley/month-390/first.png) 都只说首次与末次 9 次 | [A](web-final/peak/month-390/first.png) 从 12 次连续 3 次降至 9 次，核对是否持续。[B](web-final/valley/month-390/first.png) 从 6 次连续 2 次回升至 9 次，观察能否保持。两次都可点到换序前、转折及末次的[六组原件](web-final/peak/month-390/order.png) | 保留[单次换序](after/order/month.md)、[多次换序](after/again_prior/month.md)与[两动作持平](after/pause/month.md)。另测[新位置高点后的反弹](after/rebound/month.md)。判断限于同一位置 |
| R11 周报与月内重点 | 同 13 场 117 组，先签 11/22 周报，[月报](before/incline_prior/month.md)与[图表](web-old/incline_prior/month-390/first.png)丢失重点 | [上斜第 2 组](web-final/incline_prior/month-390/first.png)连续 4 次回落，末五条 15、12、10、9、8。[点按依据](web-final/incline_prior/month-390/point5.png)核对同一组。[下载件](after/incline_prior/month.md)先列对应跟进，共用计划提示只列一次 | [平板第 1 组](after/dense_prior/month.md)同样保留。[两组同降](after/two_prior/month.md)、[换器械](after/split_prior/month.md)、[换重](after/moved_prior/month.md)、[余力变化](after/effort_prior/month.md)分别保留详细对照 |

R05 由旧版 `observation_prose.py` 第 430–465 行把文案差异当成方向差异引起。现在只按有资格的末段方向归类。共享增减量还要求同一动作、不同组位、同一对场次及相等次数差。R08 由旧版 `report_highlights.py` 第 109–130 行把换序后多条记录压缩到首尾引起。新签发直接保留新位置连续比较段和原组。R11 旧版同文件第 6–29 行遇到任何跟进便退出。现在区分同条件观察与不能比较的订正、执行变化，保留单一明确的连续下降，遇到多条同等变化分别看。

[新增回归文件](../../../tests/integration/test_monthly_decisions_426.py)共 24 例。旧版 18 项失败、6 项对照通过。额外发现另场次中止后，短标题会盖过已有的受限提醒。用 15、12、10、9、8 次后再因痛中止 0 次复现，修正后标题优先提示受限，仍可查走势和中止原组。第一轮回归发现相反方向动作的“分化”提示丢失，已保留该提示。独立审阅下载件又发现跟进组位、计划提示反复出现，6 组小样本和 9 组密集样本已分别验证。

## 复盘入口和兼容

- [修前 8 次](web-old/)、[新版 24 次](web-final/)及[旧版签发在新版重开 6 次](web-history/)，共 94 次原组弹窗，76 次下载。真实 Streamlit 入口、Chromium、本机合成时钟。包括菜单进入、签发、历史选择、切换同期、按键开关弹窗、焦点返回、刷新和重下。逐次保存 `result.json`。菜单生成的[新原文](web-final/incline_prior/month-390-menu/download.md)独立保留。
- [390×844 浅色](web-final/incline_prior/month-390/first.png)首屏可见重点、图形、行动、安全条件。[1440×900 深色](web-final/incline_prior/month-1440/first.png)与 [320 宽 150% 字号](web-final/incline_prior/month-320/first.png)无页面横向溢出。大字版需纵滚查看行动，日期保持单行，五柱同底。原组详情中的长时间戳可换行。
- [历史读回](history.json)包含旧版和新版共 72 份签发。逐库复制后用 4.26 打开，核对原 ID 和 UTF-8 下载字节，再读签发表验证原始数据未变。[复核脚本](compare.py)在保留的结果上可直接运行。相同内容的重复下载只存哈希和一份原文。

重放请激活开发环境，设置 CHROME，使用两个独立源码目录和未使用的临时路径。实际采集按同样参数分组并行，脚本提供顺序重放。

```bash
bash artifacts/decision_426/periods/replay.sh "$SOURCE_425" "$SOURCE_426" "$RUN/periods"
```
