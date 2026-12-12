# 补丁验证与回滚

[复现](replay.md) · [补丁](healthzip-4.19.patch) · [逐文件校验](checks/patch.json) · [回到对照](index.html)

本包提供相对 `d1210885c218f3f31e4a48aeb40f5b2a98dd568a` 的代码补丁，含产品、测试、工具、说明和 README。证据目录单独分发。没有包含工作区原有删除项、PDF、旧交付件或其他未跟踪资料。当前工作区已经包含本次修改，无需再套一次。

## 验证副本

从仓库根目录执行。以下命令用无索引的临时副本，不写工作区代码或已有数据库。

~~~bash
set -eu
P="$PWD/artifacts/decision_419/healthzip-4.19.patch"
D="$(mktemp -d)"
git archive d1210885 -- src tests tools README.md docs | tar -xf - -C "$D"
(
  cd "$D"
  export GIT_CEILING_DIRECTORIES="$(dirname "$D")"
  git apply --check "$P"
  git apply "$P"
  git apply --reverse --check "$P"
  git apply --reverse "$P"
)
~~~

## 需要撤回时

先停止该副本的工作台和任务，保留现有源码、数据库及关联文件的一致备份。另建干净目录运行基线，是查看旧代码的最安全方式。在只应用了这份补丁的独立副本内，先将各文件与 `checks/patch.json` 的修后 SHA-256 比对，确认无后续改动，再运行上述最后两条反向命令。若有其他修改或检查失败，请在副本逐项合并差异，保留后续工作。反向补丁会移除本次新增的源码和测试文件。

本次未对用户数据库执行迁移。代码回退不会撤销用户主动填写的实绩、归属、草稿或签发。请保留这些数据和原始下载。4.19 读取 4.17、4.18 已在合成库实测。反方向用旧程序读取已写入新签发的库未验，不要用旧程序直接打开当前真实库。反向补丁未在用户工作区实际执行。
