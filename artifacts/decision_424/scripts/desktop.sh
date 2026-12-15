#!/bin/bash
set -eu
o="$1"; mkdir -p "$o/reports"
for f in questions progress free; do
  sed -e 's/width=390,height=844/width=1440,height=900/g' -e "s/'width':390,'height':844/'width':1440,'height':900/g" -e "s/p.get_by_role('button',name='菜单 · 训练').first.click()/p.locator('.st-key-desktop_navigation').get_by_text('复盘',exact=True).click()/" -e "s/p.get_by_role('button',name='复盘',exact=True).first.click()/p.get_by_text('复盘范围',exact=True).wait_for()/" "$E/root/$f.py" > "$o/$f.py"
  (set +e; python "$o/$f.py" >"$o/$f.log" 2>&1;echo $? >"$o/$f.exit")&
done
cp "$E/reports/probe.py" "$o/reports/"
sed 's/width=390)/width=1440);p.set_viewport_size(dict(width=1440,height=900))/' "$D/scripts/downloads.py" >"$o/downloads.py"
(set +e;python "$o/downloads.py" "$o/reports" >"$o/downloads.log" 2>&1;echo $? >"$o/downloads.exit")&
wait
for f in "$o"/*.exit; do echo "$f $(cat "$f")"; done
! grep -n 'Traceback' "$o"/*.log
