# 03 与 04　同一场跑步、不同能量和 XML 重排

本轮用 4.24 交付提交 `cda61244`、原 4.25 候选 `f5fbbbb8`、最终冻结副本做对照。每版新建 16 个服务样本库。浏览器在独立工作区实际上传 ZIP、核对记录、切换回放和下载文件。各屏同名 TXT 是页面可读全文，目录中的 `browser.json` 记录操作后另一个只读 SQLite 连接查到的值、单选状态和页面宽度。

## 03　先数场次，再看能量

| 观察 | 4.24 | 原候选 | 最终 |
|---|---|---|---|
| 缺失和 350 kcal，两种顺序 | 2 场、120 分钟 | 1 场、60 分钟 | 1 场、60 分钟、350 kcal |
| 320 与 350 kcal，整场附属统计为 320 | 2 场、120 分钟 | 运动页待核对，身体活动能量仍为 320 | 两处均不计争议值，运动仍为 60 分钟 |
| 350 kJ 后传 350 kcal | 只见首值，折算 83.65 kcal | 可核对 | 两个原值都可见，确认前不计入 |
| 未知单位附带整场 320 kcal | 运动页取回 320 | 运动页取回 320 | 未知值不可选，附属统计也不代填 |
| 人工选了 350，旧 320 同步版本 1 再到，随后版本 3 又报 320 | 已拆成两场 | 一直沿用 350 | 同版本不撤销，版本 3 重新核对，只有两个不同数值可选 |

[4.24 服务与数据库](base/matrix.json) · [原候选](candidate/matrix.json) · [最终](final/matrix.json)。每行的 `kcal` 取自运动记录，`activity` 取自身体页所用的活动能量分析。空数组表示这里没有合格的活动能量流。总能量和活动能量含义不同，人工确认总能量不会造出一条活动测量。若整场统计恰好等于已拒绝的值，也不再用它补回。独立健康样本和活动圆环保留各自口径。

正常对照包括同包重传、只改导出标记、350 kcal 与 1464.4 kJ 等价、真实 0、同期四个不同来源标识或设备的独立运动、同一来源不同同步标识。对导入后仅出现的等值换算，保留原值和单位。来源标识、运动类型、起止时间、来源设备、时长及距离共同约束同场判断。没有可靠版本时，不能根据到达顺序推断哪份正确。

### 在屏幕上复核

1. 对照[旧版导入](base/390/02-dispute.png)、[候选回执](candidate/390/02-dispute.png)和[最终回执](final/390/02-dispute.png)。最终回执显示日期并提供核对入口。
2. [训练里的运动记录](final/390/05-session.png)只算一次 60 分钟。展开[两种能量](final/390/06-choices.png)后确认按钮禁用。[选 350 kcal](final/390/07-select.png)才可[确认](final/390/08-confirmed.png)。[同版本再到](final/390/09-rejected.txt)保留选择，[第三种数值](final/390/10-new.png)重新提示核对。
3. 点回执上的“核对运动能量”进入[运动当天](final/390/10b-date.png)。[三个候选均未默认选中](final/390/11-reopened.png)。[回放至 12 月 11 日](final/390/12a-earlier.png)看不到 15 日才导入的运动。把回放结束日调到[15 日](final/390/12-replay.png)可读候选但无法写入。核对许可还绑定工作区、当前运动修订与候选内容。另一连接追加版本会使旧许可失效。
4. [手机逐步读回](final/390/browser.json)和[桌面逐步读回](final/1440/browser.json)分别来自 390×844 和 1440×900 的 Chromium 新库。最终两组都在体重单选出现后直接点选，不再等待整张图表。早期快点曾遇到 pandas 初始化尚未完成的页面异常，主题初始化修正后本轮未再出现。这里没有验证所有并发时序、真机、Safari 或真实模型。

## 04　记录可换序，人工决定保持

晨重 78 kg、晚重 82 kg，另一次导入把晚重订正为 80。先[由用户核对选择](final/390/03-weight.png)，再反转元数据条目。4.24 再次要求[从两个 80 中选择](base/390/04b-weight-after.png)，[原候选](candidate/390/04b-weight-after.png)与[最终](final/390/04b-weight-after.png)都保留最近实测 80、日中位数 79。原候选这一项已经正确。

在 `matrix.json` 的 `multiplicity` 看同一暂停事件及整场统计。换序时二者仍各 1 条。输入含两个同样事件时保留 2 条。再为每个事件增加一个重复元数据键值后，这组新内容也保留两份，合计 4 条事件、2 条统计。原始条目排列不被排序回写。

## 旧库与冻结原文

[七个真实旧版合成库](base/older/migration.json)分别用旧产品导入并保存选择。每库经 SQLite backup 复制后，分别执行[修订 10 到 11](candidate/older/migration.json)、[10 到 12](final/older/migration.json)与[11 到 12](final/from-candidate/migration.json)。这里指 `repository_migration_revision`，`schema_version` 仍为 5。每次测试都在完成迁移步骤后、提交前注入中断，核对回滚，再正常升级并重开。保留每条已有 `source_revision` 整行摘要，原有人工选择不改写。

- 没有 UUID 但有相同同步标识，或者有完整匹配的来源、设备、时长、距离及起止时间时，原候选升级后仍有两条主记录参加统计。最终只计一场并核对能量。旧版只在原元数据留下的单位差异也进入核对。
- 不同同步标识保留两场。没有标识、设备和距离的旧样本仍保留两条，标明可能重复。缺批次依据的旧子项标成 `legacy_duplicate_unverified` 存档。原来已明确选择两条独立称重的场景，只有额外行都能证明是原条目换序时才恢复原选择。
- 本地没有保存的历史身份、丢失的原始批次或版本不能凭现库复原。再次提供旧 ZIP 时会按新规则单独扫描运动一次，尝试恢复以前遗漏的独立场次，不扩大周期数据权限。升级前另做完整备份。回退时保留新库，用旧程序打开升级前副本。
- 两个视口各在旧版实际签发、下载一份月报，再分别在两版独立副本重开下载。对照 [390 旧签发](base/390/signed.json)、[候选](candidate/reopen-390/signed.json)、[最终](final/reopen-390/signed.json)和 [1440 旧签发](base/1440/signed.json)、[候选](candidate/reopen-1440/signed.json)、[最终](final/reopen-1440/signed.json)。四次重下均与各自旧件逐字节摘要相同，签发身份和载荷不变。交付中只存摘要与界面证据。

## 证据边界与复跑

原候选既有 Apple 核对测试 18 项通过。新增 12 例在[原候选](candidate/regression.json)有 1 项通过、7 个断言失败、2 个只读参数接口缺失、2 个应为单场却读到两场的解包错误。[最终 12 项通过](final/regression.json)，均计入[81 项专项](final/subset.json)，不重复累计。三版共 78 份浏览器画面，21 次成组迁移检验，另有 4 次历史月报重开。逐条旧修订核对共 487 次，包含不同升级路径复查同一旧行。

仅离线审查可在本目录执行 `python -B verify.py`。复跑需使用已装项目依赖的 Python、Chromium、Playwright、中文字体、gcc、可加载测试共享库的临时目录。设好 `CHROME`。在最终仓库根目录开始，`BASE`、`CAN` 分别指独立的 4.24、原候选源码目录。脚本使用仓库已有的合成时钟助手，将临时工作区应用和浏览器时间设为上海时间 2026 年 12 月 15 日。仅允许本机回环。所有新数据库和本机日志都留在临时区。

```bash
set -euo pipefail
A="$PWD/artifacts/decision_425/apple"
RUN="$(mktemp -d)/apple"
export CALENDAR_HELPERS="$PWD/artifacts/decision_423/nav"
export NEW_TEST="$PWD/tests/integration/test_apple_revision_visibility_425.py"
(cd "$BASE" && bash "$A/run.sh" base "$RUN")
(cd "$CAN" && bash "$A/run.sh" candidate "$RUN")
bash "$A/run.sh" final "$RUN"
PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training" python -B "$A/subset.py" "$RUN/out/final/subset.json"
python -B "$A/verify.py" "$RUN/out"
```

`run.sh` 只在三阶段间复用同一临时根目录。重跑整轮请新建临时区。原候选的新增用例预期失败，核对具体失败种类及正常对照后才算复现。新库随机标识和实际可见时间可不同，摘要在同一次签发内比较。
