# S4 手机离线恢复真机核验

实体手机尚未验证。每项记录机型、系统版本、浏览器版本、仓库提交、时区、原启用编号、新启用编号、操作编号、截图和电脑查询结果。没有重现指定中断点时，标为“未验证”。下列练习只使用合成训练，桌面 Chromium 的结果单独记录。

## 准备合成库

在已安装依赖的仓库根目录，用 Bash 执行下列命令。将 `PHONE_IP` 改为电脑在隔离测试网络上的地址。每一项测试都从头执行一次，使用新的测试浏览器配置和同一个配置下的同一份下载文件。不要接入日常数据库、账号或手机自动同步工具。

```bash
umask 077
PHONE_HOME=$(mktemp -d) || exit 1
PHONE_IP=192.168.1.23
phone_python() {
  env -i PATH="$PATH" HOME="$PHONE_HOME" TMPDIR="$PHONE_HOME" \
    XDG_CONFIG_HOME="$PHONE_HOME/config" XDG_DATA_HOME="$PHONE_HOME/data" \
    XDG_CACHE_HOME="$PHONE_HOME/cache" PYTHONPATH="$PWD/src" \
    HEALTHZIP_SYNC_TOKEN="${PHONE_TOKEN:-}" python "$@"
}
PHONE_TOKEN=$(phone_python -c 'import secrets; print(secrets.token_urlsafe(24))')
phone_python -m healthzip workspace-init "$PHONE_HOME/original.db"
phone_python - <<'PY'
from contextlib import closing
from pathlib import Path
from healthzip.db.repository import Repository
from healthzip.training import TrainingService

with closing(Repository(Path.home() / "original.db")) as repo:
    service = TrainingService(repo)
    for session, rows in (("A", [7]), ("B", [7, 6])):
        service.start_session("合成 " + session, session_id=session)
        service.add_exercise(session, "psa.ex.smith_incline_press",
            {"load_basis": "external_total_kg", "load_basis_confirmed": True},
            session_exercise_id="move-" + session)
        for n, reps in enumerate(rows, 1):
            service.add_set("move-" + session,
                {"completion_state": "completed", "load_unit": "kg", "load_value": 40, "reps": reps},
                set_id=session + str(n))
PY
phone_python -m healthzip --db-path "$PHONE_HOME/original.db" backup "$PHONE_HOME/seven.db"
phone_receiver() {
  phone_python -m healthzip serve --bind "$PHONE_IP" --port 18765
}
phone_check() {
  phone_python - <<'PY'
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.db.workspace import active

state = active()
print(state["path"], state["workspace_uuid"], state["activation_id"])
with closing(Repository(state["path"], read_only=True)) as repo:
    for sql in (
        "SELECT session_uuid,session_status,revision FROM strength_session ORDER BY id",
        "SELECT set_uuid,revision,load_value,load_unit,reps,rir,completion_state,deleted_at FROM strength_set ORDER BY id",
        "SELECT e.event_id,e.action,e.entity_id,e.status,o.status FROM training_event e "
        "JOIN training_outbox o USING(event_id) ORDER BY e.rowid",
        "SELECT event_id,base_revision,current_json,proposed_json FROM training_conflict WHERE resolved_by_event_id IS NULL"):
        for row in repo.rows(sql):
            print(tuple(row))
    assert repo.one("PRAGMA integrity_check")[0] == "ok"
    assert not repo.rows("PRAGMA foreign_key_check")
PY
}
phone_receiver
```

手机连接同一测试网络，访问 `http://电脑地址:18765/training/offline?download=1`，用支持本地 HTML 和持久存储的浏览器打开下载文件。展开“连接与本机保存”，填写 `http://电脑地址:18765` 和终端显示的本次 token，点“连接并缓存目录”。确认能看到合成 A、B。设备只提供静态预览、禁止本地存储或无法连接时，记录具体限制和系统提示。

在电脑执行其他命令前按 Ctrl+C 暂停接收器，在原终端执行 `phone_check`，按需运行 `phone_receiver` 继续。全程不转发端口，不把 token 放入截图或报告。用“导出本机记录备份”保留每次中断前后的 JSON，核对 `token` 为空，记录 `target`、`device_id`、`outbox` 中的 `event_id`、`arguments.expected_basis`、`previous_event_id` 和对应的 `receipts`。

## 逐项核验

- [ ] **飞行模式录两组**　继续合成 A，断开 Wi-Fi 和蜂窝网络。两次点“新增一组草稿”，分别填 47.5 kg × 9、RIR 0 和 52.25 kg × 11、RIR 2，逐组点“确认完成”。两次新增和两次确认共四个操作。导出备份，彻底关闭浏览器，保持断网重新打开原文件。四个编号仍在。恢复网络并同步两次。电脑 A 原有的 7 次组不变，两条新增组均为修订 2，手机四个编号在电脑各有一条已应用回执，待发为零。再次断网重启检查实绩。
- [ ] **发送前退出**　将合成 A 第一组改为 9 次并确认。用真机远程调试器在 `sendEvents` 调用 `request('/v1/training/events', …)` 之前暂停。点击同步，确认本机已有原编号和依据，电脑还没有该事件，终止手机浏览器。重开并用原编号同步，电脑应从 7 次修订 1 变为 9 次修订 2。
- [ ] **电脑提交后丢响应**　合成 A 改为 9 次并确认。用下方命令替代普通接收器，点同步。接收器只丢弃第一份已应用的响应。手机应提示结果未知，电脑已为 9 次。关闭浏览器，重开原文件，重启普通接收器，按原编号同步两次。修订仍为 2，操作只生效一次。
- [ ] **收到回执但清队列前退出**　同样改为 9 次，在调试器的 `acceptReceipt(event,receipt)` 入口暂停。检查真实返回的 `event_id`、`status=applied`、`publication=confirmed` 与本机尚在的待发项。终止浏览器，重开后重试，核对同一编号、摘要和修订 2，待发为零。
- [ ] **独立组和整场依赖**　合成 B 离线分别改为 9、11 次并确认，点“结束并保存反馈”。电脑执行下方 `phone_change B1 12` 后重启接收器。联网同步两次再重启手机。第一组应展示电脑 12 与手机 9 两种值，第二组为 11，第一组冲突和结束请求仍在手机，电脑 B 仍进行中，无结束事件。
- [ ] **回到较早副本**　电脑执行 `phone_change A1 10 close`，重启接收器，手机重新连接并点开合成 A。确认已结束、10 次、没有待发。执行下方恢复步骤。重新配对并再次连接两次，当前 A 为进行中、7 次，输入可编辑。
- [ ] **换代时还有输入**　重复上一项。在切换前，另在合成 B 将第一组改为 9 次，用丢响应接收器完成一次同步。离线将第二组改为 11 次并确认，再在同组输入 13 次，保留为未提交的草稿。导出备份后切换。检查旧编号、未知结果、未发操作、未提交的 13 次都有可查原件。重新配对只核对目标和原回执，电脑 B 仍为 7、6。旧提议经明确确认后如产生新编号，须用 `replaces` 关联原编号，另点同步前不得写入。
- [ ] **同路径重新启用**　离线保存一项更正，电脑执行 `phone_python -m healthzip workspace-activate "$PHONE_HOME/original.db"`，核对启用编号已变。重启接收器，先直接按同步，电脑不得收到旧操作。重新连接后核对两次启用编号和旧请求。再按下一节单独测一次旧响应延迟返回。

### 延迟送达旧启用期的响应

用新的合成环境，手机把 A 改为 9 次并确认。在这个合成页面的远程调试控制台执行下列代码。它只延后交付一份已解码的响应，页面在等待期间仍可操作。

```js
(() => {
  const parse = Response.prototype.json
  Response.prototype.json = async function () {
    const reply = await parse.call(this)
    if (this.url.endsWith('/v1/training/events')) {
      Response.prototype.json = parse
      console.log(reply.activation_id, reply.results[0].event_id)
      await new Promise(resolve => { window.releaseTestReceipt = resolve })
    }
    return reply
  }
})()
```

点击同步，看到控制台输出旧启用编号与操作编号后，停止接收器，按恢复步骤切换至新路径。重新连接，看到恢复核对提示后，在控制台执行 `releaseTestReceipt()`。旧响应不得删除待核对请求，当前副本不得收到 9 次。核对原件后再显式配对。

### 丢弃一次已应用响应

```bash
phone_python - "$PHONE_IP" <<'PY'
import os, sys
from healthzip.db.workspace import active
from healthzip.sync_server import _HealthZipHandler, serve

normal = _HealthZipHandler._respond
def drop_once(self, status, data):
    if self.path == "/v1/training/events" and status == 200 and data["results"][0]["status"] == "applied":
        _HealthZipHandler._respond = normal
        print("仅中断这一次回执", data["results"][0]["event_id"], flush=True)
        self.close_connection = True
        return
    normal(self, status, data)

_HealthZipHandler._respond = drop_once
serve(active()["path"], bind=sys.argv[1], port=18765, token=os.environ["HEALTHZIP_SYNC_TOKEN"])
PY
```

### 电脑端合成更正

```bash
phone_change() {
  phone_python - "$@" <<'PY'
import sys
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.db.workspace import active
from healthzip.training import TrainingService

key, reps, *flags = sys.argv[1:]
with closing(Repository(active()["path"])) as repo:
    service = TrainingService(repo)
    saved = service.edit_set(key, {"reps": int(reps)}, base_revision=1)
    assert saved["status"] == "saved"
    if flags == ["close"]:
        session = service.get_session("A")
        service.end_session("A", base_revision=session["revision"], expected_children=session["child_digest"])
PY
}
```

### 恢复步骤

停止接收器，保留旧库和手机原件。在新路径还原最初副本，确认工作区 UUID 不变且启用编号已变。

```bash
phone_python -m healthzip restore "$PHONE_HOME/seven.db" "$PHONE_HOME/restored.db"
phone_python -m healthzip workspace-activate "$PHONE_HOME/restored.db"
phone_check
phone_receiver
```

手机点“连接并缓存目录”后先导出原有队列与回执，再点“按原请求核对备份缺口”。对照目标、原编号、电脑当前值与本机输入，确认无误后点“确认核对结果并重新配对”。在同步状态查看上次启用的原记录与输入。核实新库没有未经确认的操作。检查结束后关闭测试接收器，保留测试证据。清理浏览器存储、移动文件或改用其他浏览器配置可能使尚未交付的内容无法找回，事先导出并核对备份。
