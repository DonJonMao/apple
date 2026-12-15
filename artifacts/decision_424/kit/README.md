# HealthZIP 4.24 开发与验收材料

把本目录放在本地仓库以外。让有权操作 HealthZIP 本地工作树的开发代理完整读取 [任务书](HealthZIP_424_Codex_Prompt.md)，按其中第 0–10 节执行。保留仓库现有改动。只在独立合成库复现，默认不提交、不推送、不部署、不使用真实模型。

## 文件说明

- [任务书](HealthZIP_424_Codex_Prompt.md) 含 20 项修改、原 4 条及新增 6 条用户流程、界面示例、回归、历史兼容和交付要求。单独使用此文件也能按文字重建样本。
- [验收表](acceptance_424.csv) 含 20 项复现、旧版证据路径、代码入口、正反例和待填的修后验证栏。打开时所有 4.24 状态均为未执行。请复制到新交付目录后填写。
- HealthZIP_423_Evidence.zip 是独立评审的合成样本、脚本及原始回执。引用的“原包”是 4.23 项目交付件，对应仓库 artifacts/decision_423 下的证据。这里不重复打包项目源码和项目原有全部截图。
- kit.json 记录核对过的提交与输入摘要。SHA256SUMS 用于核对本目录。expected_423.json 是用新要求检查旧版归档时得到的预期差异。

## 单独核验本包

在解压后的本目录使用 Bash 与 Python 3.11+ 运行。第一条命令采用 GNU Coreutils。该过程不需要产品数据库或模型。

```bash
sha256sum --quiet -c SHA256SUMS
export RUN="$(mktemp -d)/check424"
python prepare.py "$RUN"
python check_first_six.py "$RUN/HealthZIP_423_Evidence"
```

最后一条检查旧版归档时应返回 1，显示六项 mismatch。0 仅说明选中的字段符合要求，2 表示缺回执或格式有变化。不能将缺失计为修复。运行 prepare.py 后，before 和 after 中仅有驱动源文件，均需在各自产品副本重新执行。请保留未修改的独立证据，单独记录真实产品测试和当前页面验证。

本包提供开发要求与历史复现依据，没有 4.24 产品实现或验收结论。
