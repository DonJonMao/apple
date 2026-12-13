/* Read-only chart controls. All pair eligibility, membership and interpretation
   come from a single signed projection. No listeners on the rest of the app. */
(() => {
  "use strict";
  const elem = (tag, cls, ...children) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    for (const child of children) if (child != null) node.append(child);
    return node;
  };
  const div = (cls, ...kids) => elem("div", cls, ...kids);
  const span = (cls, ...kids) => elem("span", cls, ...kids);
  const strong = str => elem("strong", "", str);
  const day = date => date ? Number(date.slice(5, 7)) + "/" + Number(date.slice(8, 10)) : "时间未记";
  const hours = n => n == null ? "未记录" : Math.floor(n/60) + ":" + String(Math.round(n%60)).padStart(2,"0");
  const show = (value, unit) => value == null ? "未填" : value + " " + unit;
  const signed = (n, unit) => n == null ? "分开看" : n === 0 ? "持平" : (n>0?"+":"−") + Math.abs(n) + " " + unit;
  const button = (cls, name, run, ...children) => {
    const btn = elem("button", cls, ...children);
    btn.type = "button";
    btn.setAttribute("aria-label", name);
    btn.dataset.hzChart = "";
    btn.addEventListener("click", () => run(btn));
    return btn;
  };
  const icon = kind => {
    const symbols = {
      target:"M12 3a9 9 0 1 0 .01 0M12 7a5 5 0 1 0 .01 0M12 11a1 1 0 1 0 .01 0",
      sleep:"M12 3a9 9 0 1 0 9 10 8 8 0 0 1-9-10M18 3v6M15 6h6",
      calendar:"M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4M17 3v4M3 10h18M7 14h2m3 0h2M7 17h2",
      chart:"M3 20h18M6 15v-5m6 5V4m6 11V8",
    };
    const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 24 24"); svg.setAttribute("aria-hidden","true");
    const path = document.createElementNS(svg.namespaceURI,"path");
    path.setAttribute("d",symbols[kind]);svg.append(path);
    return span("hz-icon "+kind,svg);
  };

  function mount(root) {
    if (root.querySelector(".hz-graph-body")) return;
    const view = JSON.parse(root.dataset.hzView);
    const {marks, sleep, scopes, coverage} = view;
    const weekly = view.period === "week";
    let scope = scopes[0], mode = weekly ? "last" : "month";
    const point = ref => marks[ref];
    const timing = p => day(p.date) + " " + p.local_time;
    const trackKey = i => i < 26 ? String.fromCharCode(65+i) : "行"+(i+1);
    const group = row => row.position == null ? "组位未确认" : "第 "+row.position+" 组";
    const rest = p => p.rest_seconds == null ? "未填" :
      (({manual:"手记",timer:"计时器",stopwatch:"秒表"})[p.rest_recorded_method] || p.rest_recorded_method || "方式未记")+" "+p.rest_seconds+" 秒";
    const identity = p => p.exercise + " · " + group({position:p.set_position}) + " · " + p.load;

    const panel = elem("dialog","hz-proof");
    panel.setAttribute("aria-label","签发时的原组与配对");
    let origin;
    panel.addEventListener("close", () => {
      if (origin?.isConnected) origin.focus({preventScroll:true});
    });
    panel.addEventListener("click", e => {
      if(e.target === panel) {
        const box=panel.getBoundingClientRect();
        if(e.clientX < box.left||e.clientX>box.right||e.clientY < box.top||e.clientY>box.bottom) panel.close();
      }
    });
    function originals(trigger, title, refs, context="") {
      origin=trigger;
      const close = button("hz-close","关闭依据",()=>panel.close(),"关闭 ×");
      const content = div("hz-proof-list", context?div("hz-note",context):null);
      for (const ref of new Set(refs)) {
        const p=point(ref), night=sleep[p.night];
        const details=elem("details","",elem("summary","","原组与修订"));
        const source = [
          "原组修订 "+p.revision+" · "+ref, "实例 "+p.session_exercise_id, "训练场次 "+p.session_id,
          p.occurred_at+" · 可见于 "+(p.available_at||"未注明"),
          [p.load_basis,p.load_unit].filter(Boolean).join(" · "), p.source_event_id,
        ];
        if(night) source.push("睡眠 "+night.ended_at, (night.protocol||[]).join(" · "),
          ...night.refs, ...(night.revisions||[]).map(x => x?.revision_sha256));
        for (const line of source) if (line) details.append(div("hz-source",line));
        const entry=elem("section","hz-proof-row",
          div("hz-between",strong(p.date+" "+p.local_time),strong(show(p.value,p.unit))),
          div("",identity(p)),
          div("hz-note","实际休息 "+rest(p)+" · 自报余力 "+show(p.rir,"次")),
          night?div("hz-night","练前主睡眠 "+hours(night.minutes)+"（"+night.minutes+" 分钟）"):null,
          details);
        entry.dataset.ref=ref;entry.dataset.revision=p.revision;
        content.append(entry);
      }
      panel.replaceChildren(div("hz-proof-head hz-glass",strong(title),close),content);
      panel.showModal(); panel.scrollTop=0; close.focus({preventScroll:true});
    }
    const evidence=(cls,label,refs,note,...children) =>
      button(cls,label,b=>originals(b,label,refs,note),...children);
    const areas=div("hz-areas");
    const body=div("hz-graph-body");
    function render() {
      const rows=scope.rows, guide=scope.guide||{}, brief=scope.brief||view.brief;
      [...areas.children].forEach((b,i)=>{
        b.lastChild.textContent=scopes[i].titles[mode];
        b.setAttribute("aria-label",b.textContent);
      });
      const multi=scopes.length>1;
      const headline=elem("h2","hz-headline",scope.titles[mode]);
      headline.dataset.hzMonthlyFirstFinding="true"; headline.setAttribute("aria-live","polite");
      const meta=weekly?day(view.start)+" 至 "+day(view.end):view.start.slice(0,7)+" · 截至 "+day(view.end);
      const amount=scope.sessions+" 场";
      const dates=scope.dates;
      const lastDate=day(dates[dates.length-1]);
      const sub=weekly?"本周已记 "+amount+" · 最近 "+lastDate+(scope.sessions===1?"，无周内走势":""):
        "已记 "+amount+" · "+(multi?new Set(rows.flatMap(r=>r.refs)).size:coverage.recorded_work_sets)+" 个工作组 · 最近 "+lastDate;
      const graph=div("hz-sheet hz-plot");
      const aside=div("hz-side");
      const foot=div("hz-chart-links");
      const context=div("hz-header",div("hz-kicker",icon("calendar"),meta+"　·　"+scope.label),headline,div("hz-note",sub));
      body.replaceChildren(context,div("hz-grid",graph,aside),foot);
      body.dataset.mode=mode;
      if(weekly) drawWeek(graph,rows);
      else drawMonth(graph,rows,foot,aside);
      for(const q of scope.pending||[]){
        const text=q.label+" · "+q.note;
        graph.append(q.refs.length?evidence("hz-question",q.label,q.refs,q.note,text+" ›"):div("hz-note",text));
      }
      const pairs=rows.flatMap(row=>row.pairs);
      const pairedRefs=[...new Set(pairs.flat())];
      // A change of task scope must never carry the other target's body facts.
      if(pairedRefs.length){
        const p=pairs[0], a=point(p[0]), b=point(p[1]);
        const moment=x=>day(x.date)+"　"+hours(sleep[x.night]?.minutes);
        const sleepLine=weekly && pairs.every(pr=>point(pr[0]).night===a.night && point(pr[1]).night===b.night)?div("hz-sleep-times",strong(moment(a)),span("hz-note","→"),strong(moment(b))):null;
        const key=weekly?"最近两次主睡眠":"练前主睡眠";
        const explanation=guide.sleep||brief.body;
        const card=evidence("hz-sheet hz-pair", "看配对 · "+scope.label,pairedRefs,explanation,
          span("hz-between",span("hz-caption",icon("sleep"),key),span("hz-more","看配对 ›")),sleepLine,
          span("hz-body-copy",explanation));
        aside.append(card);
      } else if(brief.body) {
        aside.append(div("hz-sheet hz-no-pair",brief.body));
      }
      const task=div("hz-sheet hz-task",div("hz-caption",icon("target"),"下一步"));
      task.append(div("hz-step",guide.next||brief.action),div("hz-safety",guide.safety||brief.safety),div("hz-update",guide.change||brief.update));
      aside.append(task);
      const tableRows=elem("tbody");
      for(const r of rows) for(const ref of r.refs){
        const p=point(ref);
        tableRows.append(elem("tr","",...[timing(p),identity(p),show(p.value,p.unit),rest(p),show(p.rir,"次")].map(v=>elem("td","",v))));
      }
      const table=elem("table","",elem("thead","",elem("tr","",...["日期","动作 / 工作组","完成","实际休息","余力"].map(v=>elem("th","",v)))),tableRows);
      foot.append(elem("details","hz-values",elem("summary","","逐组数据表与实记休息"),table));
    }

    function drawWeek(graph,rows) {
      const aligned=mode==="aligned";
      const controls=div("hz-toggle hz-glass");
      for(const [value,label] of [["last","比上次"],["aligned","比上周同期"]]){
        const change=button("",label,()=>{
          if(mode===value)return;
          mode=value;render();body.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
        },label);
        change.setAttribute("aria-pressed",String(value===mode));controls.append(change);
      }
      const positions=new Set(rows.map(group)),units=new Set(rows.map(r=>r.unit));
      graph.append(div("hz-between hz-control-line",strong((positions.size===1?group(rows[0]):"工作组")+(units.size===1?" · "+rows[0].unit:"")),controls));
      const scales=new Map();
      const labels=rows.map(r=>{
        const pair=r[mode];
        scales.set(r.unit,Math.max(scales.get(r.unit)||0,pair.before||0,pair.after||0));
        if(aligned)return ["上周同期 "+pair.sizes[0]+" 场","本周 "+pair.sizes[1]+" 场"];
        const [a,b]=pair.refs.map(point);
        if(!b)return ["无参照","本次 "+day(a.date)];
        return ["上次 "+(a.date===b.date?timing(a):day(a.date)),"本次 "+(a.date===b.date?timing(b):day(b.date))];
      });
      const shared=new Set(labels.map(x=>x.join("|"))).size===1;
      const legend=([a,b])=>div("hz-legend",span("hz-prev",a),span("hz-latest",b));
      if(shared)graph.append(legend(labels[0]));
      if(aligned){
        const dates=rows[0].aligned.windows;
        graph.append(div("hz-note hz-dates","各期中位数 · "+dates.map(([a],i)=>day(a)+" 至 "+day(rows[0].aligned.through[i])).join(" 对 ")));
      }
      for(const [i,r] of rows.entries()){
        const pair=r[mode];
        const refs=pair.refs.length?pair.refs:r.refs;
        const delta=signed(pair.delta,r.unit);
        const note=pair.reason||(pair.delta==null?"缺少连续、可比的"+(aligned?"同期样本":"上次记录"):"");
        const label=r.name+" "+group(r)+" "+r.load+"，"+labels[i][0]+" "+show(pair.before,r.unit)+"，"+labels[i][1]+" "+show(pair.after,r.unit)+"，"+delta;
        const name=span("hz-row-label",strong(r.name),span("hz-note",(positions.size===1?"":group(r)+" · ")+r.load));
        const bars=span("hz-bars");
        const scale=scales.get(r.unit);
        for(const [k,n] of [pair.before,pair.after].entries()){
          const bar=span("hz-bar "+(k?"current":"previous"));
          bar.dataset.value=n??"";bar.style.width=(n!=null&&scale>0?100*n/scale:0)+"%";
          bars.append(span("hz-bar-line",bar,span("hz-num",n??"—")));
        }
        if(!shared)graph.append(legend(labels[i]));
        const detail=aligned?pair.windows.map(([a,b])=>a+" 至 "+b+"（不含）").join("，"):"";
        const item=evidence("hz-week-row",label,refs,detail||note,name,bars,span("hz-delta"+(pair.delta < 0?" fall":""),delta+" ›"));
        item.dataset.row=i;graph.append(item);
        if(note)graph.append(div("hz-note hz-barrier",note));
        if(r.followup && (r.followup.status!=="observed_level" || r.followup.refs.length===2)){
          graph.append(evidence("hz-question","上次关注 · "+r.name+" "+group(r),r.followup.refs,r.followup.note,r.followup.note+" ›"));
        }
      }
    }

    function drawMonth(graph,all,foot,aside){
      const lines=scope.tracks.map(indices=>indices.map(i=>all[i]));
      const rows=lines.map(group=>group[0]);
      const units=new Set(rows.map(r=>r.unit));
      const refs=[...new Set(all.flatMap(r=>r.refs))];
      const sessions=new Map();
      for(const ref of refs){
        const p=point(ref);
        const slot=sessions.get(p.session_id)||{date:p.date,time:p.local_time,at:Date.parse(p.occurred_at),refs:[]};
        slot.at=Math.min(slot.at,Date.parse(p.occurred_at));slot.refs.push(ref);sessions.set(p.session_id,slot);
      }
      const slots=[...sessions.values()].sort((a,b)=>a.at-b.at);
      const perDate=new Set(slots.map(s=>s.date)).size===slots.length;
      const labels=slots.map(s=>perDate?Number(s.date.slice(-2))+" 日":day(s.date)+" "+s.time);
      const scales=new Map();
      for(const ref of refs){
        const p=point(ref);
        scales.set(p.unit,Math.max(scales.get(p.unit)||0,p.value||0));
      }

      const tracks=rows.map(row=>{
        const track=new Map();
        for(const ref of row.refs){
          const id=point(ref).session_id;
          if(!track.has(id))track.set(id,[]);
          track.get(id).push(ref);
        }

        return track;
      });
      const repeated=new Set(rows.map(r=>r.name)).size!==rows.length;
      graph.append(div("hz-between",span("hz-caption",icon("chart"),"按训练场次"+(units.size===1?" · "+rows[0].unit:"")),
        span("hz-note",new Set(rows.map(group)).size===1?group(rows[0]):"工作组 × 场次")));
      const selectors=[];
      const summary=div("hz-selection");
      const selectedText=div("hz-selected-note");
      selectedText.setAttribute("aria-live","polite");
      let selected=slots.length-1;
      const choose=(i,clicked=false)=>{
        selected=i;
        selectors.forEach((b,j)=>b.setAttribute("aria-pressed",String(i===j)));
        const slot=slots[i], values=slot.refs.map(point);
        const prev=all.flatMap(r=>r.pairs).filter(pair=>slot.refs.includes(pair[1]));
        const notes=[...new Set(prev.filter(([a,b])=>point(a).value!==point(b).value).map(([a,b])=>show(point(a).value,point(a).unit)+" → "+show(point(b).value,point(b).unit)))];
        const nights=[...new Set(values.map(p=>p.night).filter(Boolean))];
        const detail=values.map(p=>p.exercise+" "+group({position:p.set_position})+" "+show(p.value,p.unit)).join("，");
        const paired=nights.length===1?sleep[nights[0]]:null;
        const note=notes.length?notes.join("、")+" · 练前睡眠 "+(paired?show(paired.minutes,"分钟"):"无法配对"):detail;
        const label=day(slot.date)+" · "+slot.refs.length+" 组";
        const groupLabel=(perDate?"看当天 ":"看本场 ")+slot.refs.length+" 组";
        summary.replaceChildren(strong(day(slot.date)+(perDate?"":" "+slot.time)), evidence("hz-more",groupLabel,slot.refs,note,groupLabel+" ›"));
        if(clicked){
          const when=day(slot.date)+(perDate?"":" "+slot.time);
          const title=when+" · 练前主睡眠 "+(paired?hours(paired.minutes):"无法配对");
          const explanation=prev.map(([a,b])=>{
            const p=point(a),q=point(b);
            return q.exercise+" "+group({position:q.set_position})+" · "+day(p.date)+" "+show(p.value,p.unit)+" → "+day(q.date)+" "+show(q.value,q.unit);
          }).join("。");
          const card=prev.length?evidence("hz-sheet hz-pair","看配对 · "+when,prev.flat(),explanation,
            span("hz-between",span("hz-caption",icon("sleep"),title),span("hz-more","看配对 ›")),
            span("hz-body-copy",explanation)):div("hz-sheet hz-no-pair",title+"。缺少与上一场的可靠配对。");
          aside.querySelector(".hz-pair,.hz-no-pair")?.replaceWith(card);
        }
        selectedText.textContent=clicked?detail:"";
        selectedText.setAttribute("aria-label",label+"，"+detail+"，"+note);
      };
      const hasSleep=refs.some(ref=>point(ref).night);
      // Paginate complete session columns. A cell never mixes two tasks.
      const renderPage=(from,width)=>{
        const panel=div("hz-matrix");
        panel.style.setProperty("--cols",Math.min(width,slots.length-from));
        const key=div("hz-side-label");
        rows.forEach((r,n)=>key.append(span("hz-cell-key"+(n===0?" first":""),trackKey(n))));
        key.append(span("hz-note","日期"));
        if(hasSleep)key.append(span("hz-night","睡眠"));
        panel.append(key);
        for(let i=from;i < Math.min(from+width,slots.length);i++){
          const slot=slots[i];
          const cells=[];
          const descriptions=[];
          rows.forEach((r,n)=>{
            const ids=tracks[n].get(point(slot.refs[0]).session_id)||[];
            const pts=ids.map(point);
            const val=pts.length===1?pts[0].value:null;
            const printed=pts.length>1?pts.map(p=>p.value??"—").join(" / "):(val??"—");
            const stop=ids.some(id=>r.breaks[id]||r.ambiguous.includes(id));
            const peak=r.peaks.some(id=>ids.includes(id))&&r.peaks.length < r.refs.length;
            const cell=span("hz-cell"+(stop?" stop":""));
            if(n===0){
              const bar=span("hz-pillar"+(peak?" high":""));
              bar.dataset.value=val??"";
              bar.style.height=(val!=null&&scales.get(r.unit)>0?val/scales.get(r.unit)*100:0)+"%";
              bar.append(span("hz-column-number",peak?span("hz-peak","高"):null,printed));
              cell.append(span("hz-well",bar));
            } else cell.append(span("hz-cell-value",printed));
            cells.push(cell);
            descriptions.push(lines[n].map(r=>r.name+group(r)).join("、")+" 各 "+printed+" "+r.unit+(stop?"，分段":""));
          });
          const nights=[...new Set(slot.refs.map(ref=>point(ref).night).filter(Boolean))];
          const duration=nights.length===1?sleep[nights[0]]?.minutes:null;
          const text=labels[i]+"，"+descriptions.join("，")+(hasSleep?"，主睡眠 "+show(duration,"分钟"):"");
          const col=button("hz-session",text,()=>choose(i,true),...cells,span("hz-date",labels[i]),
                    hasSleep?span("hz-night",duration==null?"—":hours(duration)):null);
          col.dataset.date=slot.date;col.dataset.session=point(slot.refs[0]).session_id;
          selectors.push(col);panel.append(col);
        }
        return panel;
      };
      const heading=div("hz-matrix-names");
      rows.forEach((r,i)=>{
        const change=r.course;
        const title=trackKey(i)+"　"+lines[i].map(r=>r.name).join("、")+(lines[i].length>1?"（各自）":"")+(repeated||new Set(rows.map(group)).size>1?" "+group(r):"")+(units.size>1?" · "+r.unit:"");
        heading.append(evidence("hz-track",title+" · "+lines[i].map(x=>x.load).join("、")+" · "+change,lines[i].flatMap(r=>r.refs),title+"，"+change,
          span("",title),lines[i].length>1?null:span("hz-note",r.load),span("hz-series-course",lines[i].length>1?"原组 ›":change+" ›")));
      });
      graph.append(heading);
      const columns=div("hz-pages");
      const layout=()=>{
        const rem=parseFloat(getComputedStyle(root).fontSize);
        const cell=Math.max(44,rem*(perDate?2.78:4.25));
        const count=Math.max(1,Math.min(8,Math.floor((graph.clientWidth-4.15*rem)/cell)));
        if(columns.dataset.count===String(count))return;
        columns.dataset.count=count;
        columns.replaceChildren();selectors.length=0;
        const list=[];
        for(let i=0;i < slots.length;i+=count)list.push(renderPage(i,count));
        if(list.length>2){
          const more=elem("details","hz-all-dates",elem("summary","","展开中间 "+(slots.length-count-list.at(-1).childElementCount+1)+" 场"));
          more.append(...list.slice(1,-1)); columns.append(list[0],more,list.at(-1));
        } else columns.append(...list);
        if(summary.childElementCount)selectors[selected].setAttribute("aria-pressed","true");
        else choose(selected);
      };
      graph.append(columns,summary,selectedText);
      for(const r of all) if(r.followup && r.followup.status!=="observed_level"){
        graph.append(evidence("hz-question","上次关注 · "+r.name+" "+group(r),r.followup.refs,
          r.followup.note,r.name+" "+group(r)+" · "+r.followup.note+" ›"));
      }
      for (const r of rows) for(const [ref,reason] of Object.entries(r.breaks)){
        graph.append(evidence("hz-question",r.label+" · "+reason,[ref],reason,day(point(ref).date)+" "+r.label+" · "+reason+"，分开看 ›"));
      }
      const middle=elem("details","hz-median",elem("summary","","月代表值与历史参照"));
      for(const row of all){
        const a=row.aligned;
        if(!a.refs.length)continue;
        const label=row.name+" "+group(row)+" · "+row.load;
        const historical=a.refs.map(point).filter(p=>p.date < view.start);
        const earlier=historical.length?"历史 "+day(historical[0].date)+" 至 "+day(historical.at(-1).date):"历史";
        const note=earlier+" · "+a.sizes[0]+" 场 "+show(a.before,row.unit)+" → 本月 "+a.sizes[1]+" 场 "+show(a.after,row.unit)+"，"+signed(a.delta,row.unit);
        const end=point(row.refs.at(-1));
        const limit=row.not_sustained?"。升幅未维持到末次（"+show(end.value,row.unit)+"）":"";
        middle.append(evidence("hz-median-row",label+" 中位数 · "+note+limit,a.refs,note+limit,strong(label),span("",note+limit+" ›")));
      }
      middle.append(div("hz-note","中位数不能代替最近一场。已记组数只反映记录，不能据此判断肌肉增减。"));
      foot.append(middle);
      layout();
      const observer=new ResizeObserver(()=>{
        if(!graph.isConnected)observer.disconnect();
        else layout();
      });
      observer.observe(graph);
    }

    if(scopes.length>1){
      for(const s of scopes){
        const label=s.label+" · "+s.sessions+" 场 · "+day(s.dates[0])+" 至 "+day(s.dates.at(-1));
        const choose=button("hz-area",label,el=>{
          scope=s;
          for(const b of areas.children)b.setAttribute("aria-pressed",String(b===el));
          render();
        },strong(label),span("",s.titles[mode]));
        choose.setAttribute("aria-pressed",String(s===scope));areas.append(choose);
      }
    }
    root.replaceChildren(areas,body,panel);
    render();
  }
  for (const root of document.querySelectorAll(".hz-decisions[data-hz-view]")) mount(root);
})();
