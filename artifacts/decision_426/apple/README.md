# Apple 健康导入与核对

合成测试 · 基线 `c4c7bd43` · 4.26 仓库迁移修订 13

## 逐项结果

| 项目 | 原入口与反例 | 修后结果 | 正例与独立邻近场景 |
| --- | --- | --- | --- |
| R04 同场运动 | 同一来源、设备、类型、起止时刻和同步 ID 的两份 ZIP，先报 4.001 km，再报 4001 m。原运动页显示 2 场、120 分钟、700 kcal | 1 场、60 分钟、350 kcal。等值转换保留两个原文，补录不清空已有值。4.99→5 km 或 59.9→60 分钟各只保留一个场次，有争议的量等待用户确认 | 4 km 和 4000 m 正反顺序。独立 ID、跨来源、设备和类型分别保留。另测同 UUID 不同同步 ID、缺来源、0.029 km、相差低于双精度的原文、订正距离后旧附属数据和历史读回 |
| R09 体重 | 08:00 78 kg，18:00 同设备、同来源 UUID 晚重依次 82、80 kg，无同步标识。原版三值都计入，显示中位数 80 | 让晚间两版待核，先显示 78。选 80 后中位数 79，最近实测 80。重排、再导入、扩大周期读取范围和重开后选择均保留 | 带同步标识时原有核对保留。换设备、换来源、不同 UUID、无 UUID、无效标识不混并 |
| R10 整场活动能量 | 同一场运动的总能量字段留空，整场附属统计为 320 和 350 kcal。原版未汇总，界面无核对入口 | 一个场次，整场活动能量待核。身体页和 W5 均不引用，选择 350 后只算一份，原始运动头仍为空。旧截止时间保持原结果 | 总能量字段冲突沿用原入口。另测同一 ZIP 内的两值、同值重复、等值 kJ、零、未知单位、子区间、身份不足和第二连接追加新版本后拒绝旧请求 |

[原包脚本重放摘要](replay.json)包含每版 16 个服务样本、8 个 Streamlit AppTest 样本和 5 个体重样本。每个样本自建临时库。修后使用[正向检查](compare.py)，旧缺陷断言只用于确认修前现象。

[新增 52 项回归](../../../tests/integration/test_apple_measurement_review_426.py)在旧版 25 通过、27 失败。失败包含旧版缺少新接口或字段，不能解读为 27 项缺陷。修后 52 项与既有 Apple、运动工作区、附属记录 59 项合跑，111/111 通过。首次相关回归发现确认运动头后屏蔽了唯一对应的已选活动统计、原有缺失说明被覆盖，均已修正。新增体重测试首次把最近读数对象当成数值，现提取对象中的 kg 核对 80，原有断言未改。

## 根因和实现

- R04 原 `importers/apple_xml.py:186–194` 先转换浮点再乘 1000，`db/apple_workouts.py:23–36` 用可变测量区分场次。现从原文十进制换算，同次来源标识必须相容。仅缺部分标识时须唯一匹配。无可靠标识仍检查物理记录，不能认定的分开保留并标示疑似重复。见 [单位与标识](../../../src/healthzip/db/apple_measurements.py#L65)、[来源观察](../../../src/healthzip/db/apple_measurements.py#L201)、[场次匹配](../../../src/healthzip/db/apple_workouts.py#L179)、[确认事务](../../../src/healthzip/db/apple_workouts.py#L268)。
- R09 原 `db/apple_history.py:29–37` 只处理同步标识。[新判定](../../../src/healthzip/db/apple_history.py#L30)要求来源、时刻与设备条件一致，且可解析的非零 UUID 与原始属性相符。随意文本 id 不会取得 UUID 权限。[现有选择事务](../../../src/healthzip/db/apple_history.py#L190)保留归档和修订。
- R10 原 `analytics/workouts.py:79–95` 只区分可汇总与无法汇总。[新入口](../../../src/healthzip/ui/workout_page.py#L20)区分整场活动统计、运动头和无法识别的记录。无可信身份时列出分歧并说明限制。可选数字按来源、工作区、修订和候选集合重新核对。[身体与问答](../../../src/healthzip/db/apple_workouts.py#L92)使用截止时间下可见的决定，未核实的选择不进入汇总。单个运动头和附属条目在同一保存点内提交，模拟附属写入失败时回滚本次运动。

## 浏览器操作

[浏览器脚本](browser.py)从正式 app.py 开始，上传合成 ZIP，点击流式导入、体重选择、能量核对、距离订正。每一步用另一 SQLite 只读连接查源行，独立服务读工作区。示例包含两场不同的跑步，11 点的等距重导和 14 点的两个附属能量值。修前 3 场、180 分钟，修后 2 场、120 分钟。待核时 350 kcal，确认第二场后 700 kcal，身体页的活动统计仅 350 kcal。第三次上传将 11 点的距离独立改为 4.2 km，选择后读到 4200 m。

| Chromium 159 | 步骤与读回 | 关键截图 |
| --- | --- | --- |
| 旧版手机浅色 | [390×844](before390/steps.json) | [导入](before390/import.png) · [运动](before390/activity.png) |
| 旧版桌面深色 | [1440×900](before1440/steps.json) | [运动](before1440/activity.png) |
| 新版手机浅色 | [390×844](after390/steps.json) | [体重](after390/weight.png) · [能量](after390/energy.png) · [距离](after390/distance.png) |
| 新版桌面深色 | [1440×900](after1440/steps.json) | [导入](after1440/import.png) · [确认后](after1440/confirmed.png) |
| 新版窄屏深色 | [320×844，150% 根字号](after320/steps.json) | [选择](after320/energy.png) · [键盘提交前](after320/focused.png) |

共 31 张页面截图。能量选择前核对按钮禁用，选择后实测键盘焦点与 Enter 确认。主容器宽度未溢出。合成时钟、Chromium、回环服务与本机数据库不代表实体设备、Safari、真实 Apple 导出、真实模型、真人理解率或线上运行。

## 数据迁移与回滚

原库不参与测试。对已保留一致备份的 4.25 副本，在首次用新版打开前执行 `upgrade.py preview`。该命令用 SQLite 只读连接列出拟合并的运动行号和转待核的体重行号，私有输出不要公开。该清单聚焦身份冲突，不计只新增测量修订的单行。升级与版本标记由仓库事务完成，旧行归档，原修订和签发保持原样。回滚应停写，留存升级后的独立副本与新增输入，用 4.25 程序配升级前备份，另行核对新增记录。

[旧库读回](old.json)及[升级回执](upgrade.json)来自真实旧检出独立建库。只读预览列出运动 1、3 和体重 2、3。注入迁移中断后，原版本、表结构和 8 条旧修订哈希未变。重试成功后 14 条修订，重开幂等。按旧截止时刻仍见 3 个原场次。

首次升级复核发现，4.25 未保留每条附属统计所属的同步版本或批次。不能把当时的父记录版本当成子记录版本。原 ZIP 正常复导不重开选择。强制重新解析后，首次出现明确版本的被拒值会再要求核对，确认后再重扫相同版本保留选择。此边界已分别实测。历史上从未保存的标识或原文无法仅靠现库恢复。

## 重放

在项目依赖已激活的独立检出中运行。设置 `BASE` 为完整旧检出路径，`CHROME` 为本地 Chromium 可执行文件，`KIT` 为原包解压目录。以下命令从 4.26 根目录开始。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
A="$PWD/artifacts/decision_426/apple"
T="$(mktemp -d)"
python -m pytest -q tests/integration/test_apple*.py tests/integration/test_workout_workspace.py tests/science/test_alternate_observations.py
python "$A/compare.py"
(
  cd "$BASE"
  export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
  bash "$KIT/replay.sh" apple > "$T/old.out"
  python "$A/upgrade.py" prepare "$T/old.sqlite"
  python "$A/browser.py" "$T/before390" 390 before
)
bash "$KIT/replay.sh" apple > "$T/new.out"
python "$A/compare.py" "$(awk 'NR==1{print $2}' "$T/old.out")" "$(awk 'NR==1{print $2}' "$T/new.out")"
python "$A/upgrade.py" preview "$T/old.sqlite"
python "$A/upgrade.py" verify "$T/old.sqlite"
for width in 390 1440 320
do
  python "$A/browser.py" "$T/after$width" "$width" after
done
```
