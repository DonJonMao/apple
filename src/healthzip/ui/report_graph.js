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
    // The first chart contract carried paired nights only. Never infer new
    // endpoint status, coverage or recommendations for a historical issuance.
    const {legacy, current, annotated, indexed, scoped, concise} = view.capabilities;
    const documentView = view.capabilities.document && view.period === "month" && !!view.facts;
    root.classList.toggle("hz-document",documentView);
    root.classList.toggle("hz-current",!legacy);
    root.classList.toggle("hz-indexed", indexed);
    const reserve = p => p.rir_label ?? show(p.rir,"次");
    const actual = p => p.actual_label || show(p.value,p.unit);
    const weekly = view.period === "week";
    let scope = scopes[0], mode = weekly ? "last" : "month";
    const selectedSessions=new Map();
    const selectedTables=new Map();
    const openedRows=new Set();
    const point = ref => marks[ref];
    const timing = p => day(p.date) + " " + p.local_time;
    const trackKey = i => i < 26 ? String.fromCharCode(65+i) : "行"+(i+1);
    const group = row => row.position == null ? "组位未确认" : "第 "+row.position+" 组";
    const rest = p => p.rest_seconds == null ? "未填" :
      (({manual:"手记",timer:"计时器",stopwatch:"秒表"})[p.rest_recorded_method] || p.rest_recorded_method || "方式未记")+" "+p.rest_seconds+" 秒";
    const identity = p => [p.exercise,group({position:p.set_position}),p.device_label,p.load].filter(Boolean).join(" · ");

    const observed = o => {
      if(!scoped||!o.time||!view.timezone||!Number.isFinite(Date.parse(o.time)))return o.time;
      return new Date(o.time).toLocaleString("zh-CN",{
        timeZone:view.timezone,month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"
      });
    };
    const reading = o => [o.label||o.metric,show(o.value,o.unit||""),o.reason].filter(Boolean).join(" ");
    const sources = o => [
      o.label+" · "+(o.time||"时刻未记"),o.available_at?"可见于 "+o.available_at:null,
      o.source,...(o.protocol||[]),...(o.refs||[]),...(o.revisions||[]),
    ].filter(Boolean);
    function conditions(p) {
      const restFacts=[];
      if(p.rest_planned!=null)restFacts.push("计划休息 "+show(p.rest_planned,"秒"));
      if(p.rest_inferred!=null)restFacts.push("依时刻推算间隔 "+show(p.rest_inferred,"秒"));
      return restFacts.join(" · ");
    }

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
    function originals(trigger, title, refs, context="", notes=[], priority=[], pairs=[], bodyProof=null) {
      origin=trigger;
      const close = button("hz-close","关闭依据",()=>panel.close(),"关闭 ×");
      const content = div("hz-proof-list", context?div("hz-note",context):null);
      if(notes.length){
        const audit=elem("details","hz-pair-notes",elem("summary","","逐项核对配对与缺口"));
        for(const note of notes)audit.append(div("hz-note",note));
        content.append(audit);
      }
      // The signed edges are authoritative. Other recorded measurements remain
      // available as background even when no strict comparison was possible.
      const linked=new Set([...(bodyProof?.refs||[]),...refs]);
      const primary=new Set(bodyProof?.refs||priority.filter(ref=>linked.has(ref)));
      if(bodyProof)pairs=bodyProof.pairs;
      const extra=(bodyProof||primary.size)&&linked.size>primary.size?
        elem("details","hz-proof-others",elem("summary","",(bodyProof?"背景记录（不计入本段配对）":"其余相关原组")+
          " · "+(linked.size-primary.size)+" 组")):null;
      const captions=new Map();
      for(const item of pairs){
        const key=item.refs[0];
        if(!captions.has(key))captions.set(key,[]);
        captions.get(key).push(item.text);
      }
      for (const ref of new Set([...primary,...linked])) {
        const p=point(ref), night=sleep[p.night];
        const details=elem("details","",elem("summary","","原组与修订"));
        const source = [
          "原组修订 "+p.revision+" · "+ref, "实例 "+p.session_exercise_id, "训练场次 "+p.session_id,
          p.equipment_instance_id?"器械实例 "+p.equipment_instance_id:null,
          p.occurred_at+" · 可见于 "+(p.available_at||"未注明"),
          [p.load_basis,p.load_unit].filter(Boolean).join(" · "), p.source_event_id,
          p.rpe!=null?"RPE "+p.rpe+" · "+(p.rpe_scale||"量表未记"):null,
          p.raw_stop_reason?"停止原因 "+p.raw_stop_reason:null,
        ];
        if(scoped)source.push(
          p.set_started_at?"组开始 "+p.set_started_at:null,
          p.rest_protocol?"协议休息 "+p.rest_protocol:null,
          p.exercise_position!=null?"动作顺序 "+(p.exercise_position+1):null,
          p.prior_completed_work_sets!=null?"组前已完成 "+p.prior_completed_work_sets+" 个工作组":null,
          p.side?"侧别 "+p.side:null,
          "动作 "+p.exercise_id,"条件 "+p.condition_id);
        if(p.review_night)source.push(...p.review_night.sources);
        if(p.late_observations)source.push(...p.late_observations);
        if(p.plan_revision!=null)source.push("动作计划 · 实例修订 "+p.plan_revision,
          p.planned_work_sets?"计划工作组 "+p.planned_work_sets:null,
          p.planned_load!=null?"计划负荷 "+show(p.planned_load,p.planned_load_unit||"单位未记"):null,
          p.planned_reps_min!=null&&p.planned_reps_max!=null?
            "计划次数 "+p.planned_reps_min+"–"+p.planned_reps_max:null);
        if(night) source.push("睡眠 "+night.ended_at,night.available_at?"可见于 "+night.available_at:null,
          (night.protocol||[]).join(" · "),
          ...night.refs, ...(night.revisions||[]).map(x => x?.revision_sha256));
        for(const o of p.observations||[])source.push(...sources(o));
        for (const line of source) if (line) details.append(div("hz-source",line));
        const entry=elem("section","hz-proof-row",
          div("hz-between",strong(p.date+(scoped?
            p.completion_state==="aborted"?" 原组时刻 ":" 结束 ":" ")+p.local_time),strong(actual(p))),
          div("",identity(p)),
          p.missing?.length?div("hz-note","该组待确认 · "+p.missing.join("、")):null,
          p.status?div("hz-status",p.status):null,
          div("hz-note","实际休息 "+rest(p)+(scoped&&p.rpe!=null?" · 自报 ":" · 自报余力 ")+reserve(p)),
          scoped&&!p.set_started_at?div("hz-note","未记录组开始时刻"):null,
          conditions(p)?div("hz-note",conditions(p)):null,
          p.review_night?div("hz-measure",p.review_night.reading):null,
          p.body_mass_kg!=null?div("hz-note","自报体重 "+show(p.body_mass_kg,"kg")):null,
          night?div("hz-night","练前主睡眠 "+hours(night.minutes)+"（"+night.minutes+" 分钟）"):null,
          ...(p.observations||[]).map(o=>div("hz-measure",reading(o),
            div("hz-note",[observed(o),o.source,scoped&&o.metric==="STATE-FATIGUE"&&!o.protocol?.length?
              "量表未确认":null].filter(Boolean).join(" · ")))),
          details);
        entry.dataset.ref=ref;entry.dataset.revision=p.revision;
        entry.dataset.evidenceRole=extra&&!primary.has(ref)?"background":"primary";
        const destination=extra&&!primary.has(ref)?extra:content;
        for(const caption of captions.get(ref)||[])destination.append(div("hz-pair-caption",caption));
        destination.append(entry);
      }
      if(extra)content.append(extra);
      const heading=scoped&&!trigger.dataset.hzFact&&trigger.classList.contains("hz-step")?
        scope.followup_focus?.title||"下一步 · 原组":title;
      if(!legacy&&heading!==context)content.prepend(strong(heading));
      panel.replaceChildren(div("hz-proof-head hz-glass",strong(legacy?title:"原组与依据"),close),content);
      panel.showModal(); panel.scrollTop=0; close.focus({preventScroll:true});
    }
    const evidence=(cls,label,refs,note,...children) =>
      button(cls,label,b=>originals(b,label,refs,note),...children);
    const areas=div("hz-areas");

    function comparison(row) {
      const a=row.last,b=row.aligned;
      const change=pair=>pair.before+"→"+show(pair.after,row.unit)+"（"+signed(pair.delta,row.unit)+"）";
      const latest=a.delta==null?"最近一场缺可比参照":"最近一场 "+change(a);
      return latest+(b.delta!=null?" · 同期中位数 "+change(b):"");
    }

    function renderBody(container,rows,brief,guide) {
      if(indexed&&scope.action_refs?.length){
        const selected=new Set(scope.action_refs);
        const primary=rows.filter(r=>r.refs.some(ref=>selected.has(ref)));
        if(primary.length)rows=[...primary,...rows.filter(r=>!primary.includes(r))];
      }
      const pairs=rows.flatMap(r=>r.pairs);
      const annotations=rows.flatMap(r=>r.evidence||[]);
      const refs=new Set([...pairs.flat(),...annotations.flatMap(e=>e.refs)]);
      if(!legacy)for(const row of rows)for(const ref of weekly?row.last.refs:row.refs){
        const p=point(ref);
        if(p.night||p.review_night||p.late_observations?.length||p.observations?.length)refs.add(ref);
      }
      const proof=scope.body_proof||view.body_proof;
      if(scoped&&refs.size)for(const ref of proof?.refs||scope.proofs?.body||[])refs.add(ref);
      const explanation=guide.sleep_coverage?guide.sleep_coverage+" "+brief.body:(guide.sleep||brief.body);
      if(!refs.size){
        if(brief.body)container.append(div("hz-sheet hz-no-pair",brief.body));
        return;
      }
      let sleepLine;
      if(weekly&&pairs.length&&scope.synthesis!=="split"){
        const selected=indexed&&pairs.find(pair=>pair.every(id=>scope.action_refs?.includes(id)));
        const [a,b]=(selected||pairs[0]).map(point);
        const moment=x=>day(x.date)+"　"+hours(sleep[x.night]?.minutes);
        if(selected||pairs.every(pr=>point(pr[0]).night===a.night && point(pr[1]).night===b.night)){
          sleepLine=div("hz-sleep-times",strong(moment(a)),span("hz-note","→"),strong(moment(b)));
        }
      }
      const topic=indexed&&!weekly&&!guide.sleep&&!guide.sleep_coverage?"身体记录与限制":scope.body_label||"身体记录";
      const key=legacy?(weekly?"最近两次主睡眠":"练前主睡眠"):
        (weekly?"最近对照":"全月")+" · "+topic;
      const label=legacy?"看配对":"看依据";
      const notes=[...new Set(annotations.map(e=>e.note).filter(Boolean))];
      const title=label+" · "+scope.label;
      const card=button("hz-sheet hz-pair",title,b=>originals(b,title,[...refs],explanation,notes,
        scope.proofs?.body,scope.body_pairs,proof),
        span("hz-between",span("hz-caption",icon(legacy||sleepLine?"sleep":"chart"),key),span("hz-more",label+" ›")),sleepLine,
        span("hz-body-copy",explanation));
      container.append(card);
    }

    function background(refs) {
      const label="背景 · "+identity(point(refs[0]))+" · 另看正常记录";
      return evidence("hz-reference hz-background",label,refs,"仅作背景，不属于受限原组。",label+" ›");
    }
    function checkList(parts,cls) {
      const list=div("hz-check-list");
      for(const part of parts){
        if(part.fact_id){
          list.append(factButton(cls,part.fact_id,"下一步 · "+part.text+" · 看原组",
            [span("hz-step-label",part.text),span("hz-more","看原组 ›")]));
        }else if(part.tracks?.length){
          const refs=[...new Set(part.tracks.flatMap(t=>t.refs))];
          list.append(evidence(cls,"下一步 · "+part.text+" · 看原组",refs,"",
            span("hz-step-label",part.text),span("hz-more","看原组 ›")));
        }else list.append(div("hz-note",part.text));
        for(const track of part.tracks||[]){
          if(track.background?.refs?.length)list.append(background(track.background.refs));
        }
      }
      return list;
    }

    function taskCard(rows,brief,guide,foot) {
      const task=div("hz-sheet hz-task",div("hz-caption",icon("target"),"下一步"));
      for(const item of scope.attempts||[]){
        const main=view.next_checks?item.refs.slice(0,1):item.refs;
        const alert=evidence("hz-attempt",item.note,main,item.note,item.note+" ›");
        if(view.next_checks&&item.refs.length>1&&(!weekly||!item.active))foot.append(background(item.refs.slice(1)));
        (item.active?task:foot).append(alert);
      }
      if(!legacy&&!indexed&&weekly){
        const opposite=rows.filter(r=>r.last.delta * r.aligned.delta < 0);
        for(const row of opposite){
          const text=(rows.length>1?row.label+" · ":"")+comparison(row);
          task.append(evidence("hz-reference",text,[...row.last.refs,...row.aligned.refs],text,text+" ›"));
        }
        if(mode==="aligned"&&rows.some(r=>r.last.delta!=null))
          task.append(div("hz-note","上方标题比同期中位数，下面按最近记录核对。"));
      }
      const action=guide.next||brief.action;
      const follow=scope.followup_focus;
      const refs=scope.action_refs||follow?.refs;
      if(documentView&&scope.check_layout){
        task.append(checkList(scope.check_layout,"hz-step"));
      }else if(weekly&&view.next_checks&&scope.checks){
        task.append(checkList(scope.checks,"hz-step"));
      }else if(indexed&&refs?.length){
        const heading=weekly&&mode==="aligned"?"下一步 · 依据最近记录":"下一步";
        const evidenceLabel=follow?"上次关注与原组":"看原组";
        const detail=follow?.status==="awaiting_observation"?
          follow.reason+"本周其余实记可点按报告标题核对。":follow?.reason||"";
        const step=evidence("hz-step",heading+" · "+action+" · "+evidenceLabel,refs,detail,
          span("hz-between",span("hz-caption",icon("target"),heading),span("hz-more",evidenceLabel+" ›")),
          span("hz-step-label",action));
        task.replaceChild(step,task.firstChild);
      } else task.append(div("hz-step",action));
      task.append(div("hz-safety",guide.safety||brief.safety),div("hz-update",guide.change||brief.update));
      if(indexed&&follow?.sources?.length){
        const original=scoped&&follow.origin_refs?.length===2;
        const more=elem("details","hz-follow",elem("summary","",original?
          "上次关注 · 最初原组与签发来源":"上次关注 · 查看签发来源"));
        if(original){
          const [start,end]=follow.origin_refs.map(point);
          const dates=p=>start.date===end.date?timing(p):day(p.date);
          const label="最初关注 · "+identity(end);
          const note=dates(start)+" "+actual(start)+" → "+dates(end)+" "+actual(end);
          more.append(evidence("hz-reference hz-origin",label+" · "+note,follow.origin_refs,
            "原判断所依据的两组，和后来记录的实绩分开核对。",strong("看最初两组 ›"),div("",note)));
        }
        for(const source of follow.sources){
          const kind=({week:"周报",month:"月报"})[source.kind]||"签发原件";
          more.append(div("hz-note",kind+" · 截至 "+source.cutoff_time.replace("T"," "),div("hz-source",source.source_id)));
        }
        task.append(more);
      }
      return task;
    }
    const body=div("hz-graph-body");
    function factButton(cls,key,title,children,background=[]) {
      const fact=view.facts[key];
      const control=button(cls,title,b=>originals(b,title,[...fact.refs,...background],"",[],fact.refs),...children);
      control.dataset.hzFact=key;
      control.dataset.kind=fact.kind;
      return control;
    }
    function detailButtons(item){
      const list=div("hz-fact-list");
      const link=(key,label)=>list.append(factButton("hz-detail-line",key,item.name+" · "+label,
        [span("",label),span("hz-more"," ›")]));
      link(item.fact_id,"本卡全部记录 · "+item.sets+" 组");
      for(const key of item.slot_facts){
        const f=view.facts[key];
        const {position,sequence}=f.values;
        const unit=point(f.refs[0]).unit;
        link(key,group({position})+" · 实记 "+sequence.map(n=>n??"未填").join(" / ")+" "+unit);
      }
      for(const d of item.execution)link(d.fact_id,d.text);
      return list;
    }
    function highlights(context) {
      if(documentView){
        for(const sibling of (scope.order||scope.highlight)?.companions||[]){
          context.append(factButton("hz-detail-line hz-companions",sibling.fact_id,sibling.text,
            [span("",sibling.text),span("hz-more"," ›")]));
        }
      }
      if(scope.order){
        const info=scope.order;
        if(!documentView&&info.others)context.append(div("hz-companions",info.others));
        context.append(evidence("hz-order-link","核对换序前后的实绩",info.refs,info.title,
          span("","查看换序前后的 "+info.refs.length+" 组实绩 ›")));
      }
      if(!scope.highlight)return;
      const {refs,title,load,others}=scope.highlight;
      if(!documentView&&others)context.append(div("hz-companions",others));
      const points=refs.slice(-5).map(point);
      const peak=Math.max(...points.map(p=>p.value));
      const recent=div("hz-mini-run");
      const label=identity(points[0]);
      context.append(div("hz-mini-label",strong(label),span("hz-note",
        (refs.length>5||points.length===5&&scope.highlight.total>5?"末五条 · ":"")+"点按查原组")),recent);
      for(const ref of refs.slice(-5)){
        const p=point(ref);
        const bar=span("hz-mini-bar");
        bar.style.height=(peak>0?p.value/peak*100:0)+"%";
        const description=p.occurred_at+" · "+label+" · "+actual(p)+" · 修订 "+p.revision;
        const date=points.filter(x=>x.date===p.date).length>1?
          span("",Number(p.date.slice(-2))+"日",elem("br",""),p.local_time):Number(p.date.slice(-2))+"日";
        recent.append(evidence("hz-mini-point",description,[ref],title+" · "+load,
          strong(actual(p)),span("hz-mini-base",bar),span("hz-note",date)));
      }
    }
    function overviewCard() {
      const overview=view.overview;
      if(!overview || (weekly&&!view.next_checks) || (!documentView&&!weekly&&overview.exercises < 2))return null;
      if(weekly){
        const card=div("hz-overview hz-sheet",div("hz-kicker",icon("calendar"),view.start+" 至 "+view.end+" · 周报"),
          strong(overview.total),div("hz-caption",icon("target"),"下一步"),checkList(view.next_checks,"hz-next-check"));
        for(const item of view.other_attempts||[])card.append(evidence("hz-attempt",item.note,item.refs,item.note,item.note+" ›"));
        return card;
      }
      const intro=div("hz-overview hz-sheet",
        div("hz-kicker",icon("calendar"),view.start.slice(0,7)+" · 全身训练 · 截至 "+day(view.end)),
        strong(overview.total));
      if(documentView){
        if(!view.complete)intro.append(div("hz-note","部分月份 · "+view.start+" 至 "+view.end));
        if(overview.extent)intro.append(div("hz-note",overview.extent));
      }
      for(const item of view.other_attempts||[])intro.append(evidence("hz-attempt",item.note,item.refs,item.note,item.note+" ›"));
      const lines=div("hz-changes");
      const affected=scopes.flatMap(s=>s.restrictions||[]).map(e=>e.ref);
      for(const item of overview.highlights) {
        const label=item.label+" · "+item.text+" · 看原组";
        if(documentView&&item.unavailable){
          lines.append(div("hz-note",item.label+" · "+item.text+" · "+item.unavailable));
          continue;
        }
        if(documentView){
          lines.append(factButton("hz-highlight-line",item.fact_id,label,
            [span("hz-kind",item.label),span("",item.text),span("hz-more","›")]));
          continue;
        }
        lines.append(button("hz-highlight-line",label,b=>originals(b,label,item.refs,
          concise?"":item.text,[],affected),
          span("hz-kind",item.label),span("",item.text),span("hz-more","›")));
      }
      intro.append(lines);
      if(overview.gaps.length)intro.append(div("hz-note","以上为记录变化，执行条件待确认。"));
      if(overview.prior_limit)intro.append(div("hz-note",overview.prior_limit));
      const bodyRefs=[...new Set(scopes.flatMap(s=>s.rows.flatMap(r=>r.refs.filter(id=>{
        const m=point(id);
        return m.night||m.review_night||m.observations?.length||m.late_observations?.length;
      }))))];
      const bodyText=view.brief.body;
      const paired=scopes.flatMap(s=>s.body_pairs||[]);
      if(bodyText&&bodyRefs.length)intro.append(button("hz-overview-body","身体记录 · "+bodyText,
        b=>originals(b,"身体记录与训练",bodyRefs,bodyText,[],paired.flatMap(pair=>pair.refs),paired,view.body_proof),
        span("hz-caption",icon("sleep"),"身体记录",span("hz-more","›")),span("",bodyText)));
      else if(bodyText)intro.append(div("hz-note","身体记录 · "+bodyText));
      const action=view.brief.action;
      const actionRefs=overview.action_refs;
      if(documentView&&view.checks){
        intro.append(div("hz-caption",icon("target"),"下一步"),checkList(view.checks,"hz-next-check"));
        for(const part of view.next_checks||[])for(const track of part.tracks){
          if(track.background?.refs?.length)intro.append(background(track.background.refs));
        }
      }else if(action&&actionRefs?.length)intro.append(evidence("hz-next-check","下一次 · "+action,
        actionRefs,view.brief.update,strong("下一步　"),span("",action),span("hz-more"," ›")));
      else if(action)intro.append(div("hz-check",strong("下一步　"),action));
      if(view.brief.safety)intro.append(div("hz-note",view.brief.safety));
      if(documentView&&view.directory.length){
        const entries=new Map();
        for(const s of scopes)for(const item of s.progress||[]){
          if(!entries.has(item.fact_id))entries.set(item.fact_id,{item,targets:[]});
          entries.get(item.fact_id).targets.push(s.label);
        }
        const directory=elem("details","hz-all",elem("summary","","查看全部 "+overview.exercises+" 个动作"),
          div("hz-note","一组可能属于多个部位，部位行不可直接相加。部分归属按各自范围列出。"));
        for(const key of view.directory){
          const {item,targets}=entries.get(key);
          const label=targets.join("、")+" · "+item.sessions+" 场 · "+item.sets+" 组 · 最近 "+day(item.rows.at(-1).date);
          directory.append(factButton("hz-directory-task",key,label+" · "+item.title+" · 本卡全部记录",
            [div("hz-note",label),strong(item.title+" ›"),div("",item.short_note),div("hz-note",item.qualification)]));
        }
        if(view.cutoff)directory.append(div("hz-note","签发依据截至 "+view.cutoff+" · "+view.timezone));
        intro.append(directory);
      }
      return intro;
    }

    // The overview is visible above every selected area. Reuse a complete
    // signed qualification only for the very same set of original rows.
    function loadDetails(item,note) {
      if(!overview||!item.latest_load_note||!note)return note;
      const refs=new Set(item.refs);
      const shown=view.overview.highlights.some(h=>h.text.includes(item.latest_load_note)&&
        h.refs.length===refs.size&&h.refs.every(ref=>refs.has(ref)));
      return shown?note.replace(item.latest_load_note,""):note;
    }

    function exerciseEntries() {
      const items=scope.progress||[];
      if(!items.length)return null;
      const list=div("hz-directory");
      const single=items.length===1&&!weekly;
      if(!single)list.append(div("hz-caption",icon("chart"),"逐场实绩 · "+scope.label));
      function entry(item,label){
        const heading=elem("summary","",strong(label),
          span("hz-note",item.sessions+" 场 · "+item.sets+" 组"));
        const card=elem("details","hz-entry",heading);
        const populate=()=>{
          if(!card.open||card.childElementCount>1)return;
          const rows=div("hz-visits");
          for(const visit of item.rows){
            const moment=day(visit.date);
            const title=moment+" · "+visit.text+" · 查原组";
            const events=(scope.restrictions||[]).map(event=>event.ref);
            if(documentView&&visit.fact_id)rows.append(factButton("hz-visit",visit.fact_id,title,
              [strong(moment),span("",visit.text),span("hz-more","›")]));
            else rows.append(button("hz-visit",title,b=>originals(b,title,visit.refs,concise?"":visit.text,[],events),
              strong(moment),span("",visit.text),span("hz-more","›")));
            if(visit.session_note)rows.append(div("hz-note","本场备注 · "+visit.session_note));
          }
          if(documentView&&item.fact_id){
            card.append(div("hz-note",item.qualification),detailButtons(item),rows);
            if(item.checks?.length)card.append(checkList(item.checks,"hz-action-check"));
            // Measured changes describe prior visits. Keep the task's forward-looking cue
            // beside them unless an active safety instruction has taken precedence.
            if(!item.checks?.length||(scope.guide?.execution_change&&!scope.attempts?.some(a=>a.active))){
              card.append(div("hz-check",item.next));
            }
            return;
          }
          const repeated=(item.latest_load_note||(concise&&single&&item.short_note))&&
            scope.notes?.[mode]?.includes(item.short_note);
          const detail=repeated?item.note.replace(item.short_note,""):loadDetails(item,item.note);
          if(detail)card.append(div("hz-note",detail));
          card.append(rows,div("hz-check",item.next));
        };
        card.addEventListener("toggle",populate);
        list.append(card);
      }
      if(scope.prior_task)entry(scope.prior_task,"最近两场 · "+scope.prior_task.title);
      for(const item of items)entry(item,single?"逐场重量、组次、余力和实休":item.title);
      return list;
    }

    function coverageNote(container, note) {
      // Only signed events can open a restriction. Retain all other sentences,
      // including why a *different* session could not be compared.
      const events=scope.restrictions||[];
      let remaining=note||"";
      for(const item of scope.progress||[]){
        if(!item.latest_load_note)continue;
        const prefix=scope.progress.length>1?item.name+" · ":"";
        remaining=remaining.replace(prefix+item.short_note,prefix+loadDetails(item,item.short_note));
      }
      for(const event of events){
        const label=event.note+" · 查受限原组";
        const link=evidence("hz-limit hz-restriction",label,event.refs,"",event.note+" ›");
        link.dataset.ref=event.ref;
        link.dataset.revision=event.revision;
        container.append(link);
        remaining=remaining.replace(event.note+"。","");
      }
      if(remaining)container.append(div("hz-coverage",remaining));
    }

    function render() {
      const rows=scope.rows, guide=scope.guide||{}, brief=scope.brief||view.brief;
      [...areas.children].forEach((b,i)=>{
        if(legacy)b.lastChild.textContent=scopes[i].titles[mode];
        b.setAttribute("aria-label",legacy?b.textContent:b.textContent+" · "+scopes[i].titles[mode]);
      });
      const multi=scopes.length>1;
      const title=scope.highlight?.title||scope.titles[mode];
      const finding=scope.finding_refs?.[mode];
      const headingLabel=scope.highlight||scope.order?"看直接依据":"本卡全部记录";
      const headline=elem("h2","hz-headline",documentView&&scope.heading_id?
        factButton("hz-finding",scope.heading_id,title+" · "+headingLabel,
          [title,span("hz-more"," · "+headingLabel+" ›")],finding):
        indexed&&finding?.length?
        button("hz-finding",title+" · 看原组",btn=>originals(btn,title+" · 看原组",finding,
          scope.notes?.[mode]||"",[],scope.proofs?.[mode]),title,span("hz-more"," ›")):title);
      headline.dataset.hzMonthlyFirstFinding="true"; headline.setAttribute("aria-live","polite");
      const meta=weekly?day(view.start)+" 至 "+day(view.end):view.start.slice(0,7)+" · 截至 "+day(view.end);
      const amount=scope.sessions+" 场";
      const dates=scope.dates;
      const lastDate=day(dates[dates.length-1]);
      const sub=weekly?"本周已记 "+amount+" · 最近 "+lastDate+(scope.sessions===1?"，无周内走势":""):
        "已记 "+amount+" · "+(multi?new Set(rows.flatMap(r=>r.refs)).size:coverage.recorded_work_sets)+" 个工作组 · 最近 "+lastDate;
      const stopped=current?Object.values(marks).filter(p=>p.completion_state==="aborted").length:0;
      const extent=(weekly?"全周 ":"全月 ")+(stopped?"有完成组的训练 ":"")+coverage.sessions+" 场 "+coverage.recorded_work_sets+" 组"+
        (stopped?" · 另有 "+stopped+" 组中止":"")+
        (multi?" · 当前"+scope.label+" "+amount:"");
      const latest="最近完成 "+lastDate+(weekly&&scope.sessions===1&&!scope.notes?.[mode]?"，无周内走势":"");
      const graph=div("hz-sheet hz-plot");
      const aside=div("hz-side");
      const foot=div("hz-chart-links");
      const context=div("hz-header",div("hz-kicker",icon("calendar"),meta+"　·　"+scope.label),headline,
        div("hz-note",legacy?sub:extent+" · "+latest));
      if(view.overview && !weekly && view.overview.exercises===1){
        context.querySelector(".hz-note").textContent=view.overview.total+" · "+latest;
      }
      if(indexed)coverageNote(context,scope.notes?.[mode]);
      if(!weekly && view.overview?.notes?.length){
        const refs=new Set(rows.flatMap(r=>r.refs));
        for(const n of view.overview.notes){
          const group=n.refs.filter(r=>refs.has(r));
          if(!group.length)continue;
          const note=day(n.date)+" 本场备注 · "+n.note;
          context.append(evidence("hz-question",note,group,"本场备注 · 修订 "+n.revision,note+" ›"));
        }
      }
      if(annotated&&!weekly)highlights(context);
      const task=taskCard(rows,brief,guide,foot);
      const grid=div("hz-grid");
      if(view.overview && !weekly && view.overview.exercises===1)grid.classList.add("hz-single");
      if(legacy)grid.append(graph,aside);
      else {
        const facts=div("hz-body-facts");
        aside.append(task);
        for(const item of scope.pending||[]){
          if(!item.prominent)continue;
          const label="上次关注 · "+item.label;
          aside.append(evidence("hz-question",label,item.refs,item.note,strong(label+" ›"),div("hz-note",item.note)));
        }
        if(multi && !overview){
          const others=div("hz-others");
          for(const other of scopes)if(other!==scope){
            others.append(div("",strong(other.label+" · "),other.titles[mode]));
          }
          aside.append(others);
        }
        if(scope.partial_body||scope.sessions>6||rows.length>4||(indexed&&!weekly&&guide.sleep)){
          grid.classList.add("hz-facts-first");
          grid.append(aside,facts,graph);
        } else grid.append(aside,graph,facts);
        renderBody(facts,rows,brief,guide);
      }
      const directory=exerciseEntries();
      if(directory)body.replaceChildren(context,directory,grid,foot);
      else body.replaceChildren(context,grid,foot);
      body.dataset.mode=mode;
      if(weekly) drawWeek(graph,rows);
      else {
        const unconfirmed=rows.filter(r=>r.unconfirmed?.length);
        if(unconfirmed.length){
          const allRecorded=scope.progress?.length ?
            elem("details","hz-all-tracks",elem("summary","","待确认条件 · 逐组原始轨迹")):graph;
          if(allRecorded!==graph)graph.append(allRecorded);
          const groups=new Map();
          for(const r of unconfirmed){
            const key=JSON.stringify([r.exercise_id,r.position]);
            if(!groups.has(key))groups.set(key,[]);
            groups.get(key).push(r);
          }
          for(const series of groups.values()){
            const refs=series.flatMap(r=>r.refs).sort((a,b)=>Date.parse(point(a).occurred_at)-Date.parse(point(b).occurred_at));
            const needs=[...new Set(series.flatMap(r=>r.unconfirmed))].join("、");
            const changes=[...new Set(series.flatMap(r=>r.changed))].join("、");
            const title=series[0].name+" · "+group(series[0])+" · "+new Set(refs.map(id=>point(id).session_id)).size+" 场实记";
            allRecorded.append(strong(title),div("hz-note",(changes?changes+"有变化。":"")+needs+"待确认，暂不比较。"));
            const strip=div("hz-recorded");
            for(const ref of refs){
              const p=point(ref), side=({left:"左侧",right:"右侧"})[p.side];
              const date=day(p.date)+(side?" "+side:"");
              strip.append(evidence("hz-record",date+" "+identity(p)+" "+actual(p),[ref],title,
                span("hz-note",date),strong(actual(p)),span("",p.load),span("hz-note","RIR "+reserve(p)),p.status?strong(p.status):null));
            }
            allRecorded.append(strip);
          }
        }
        if(unconfirmed.length!==rows.length){
          if(unconfirmed.length)graph.append(div("hz-caption","各组原始轨迹 · 待确认的记录分开列示"));
          if(indexed&&scope.tables?.length){
            drawTables(graph);
            const full=elem("details","hz-all-tracks",elem("summary","","全场轨迹、换序和身体记录"));
            const tracks=div("hz-plot");
            full.append(tracks);
            graph.append(full);
            drawMonth(tracks,rows,foot,aside);
          } else drawMonth(graph,rows,foot,aside);
        }
      }
      const pending=indexed&&scope.pending?.some(q=>!q.prominent)?elem("details","hz-median",elem("summary","","其他待跟进的原组")):null;
      if(pending)foot.append(pending);
      for(const q of scope.pending||[]){
        if(q.prominent)continue;
        const text=q.label+" · "+q.note;
        (legacy?graph:pending||foot).append(q.refs.length?evidence("hz-question",q.label,q.refs,q.note,text+" ›"):div("hz-note",text));
      }
      if(legacy){
        renderBody(aside,rows,brief,guide);
        aside.append(task);
      }
      const details=elem("details","hz-values",elem("summary","","逐组数据表与实记休息"));
      foot.append(details);
      const populate=()=>{
        if(!details.open||details.querySelector("table"))return;
        const tableRows=elem("tbody");
        for(const r of rows) for(const ref of r.refs){
          const p=point(ref);
          const key=indexed?evidence("hz-value-source",timing(p)+" · "+identity(p)+" · "+actual(p),[ref],"",identity(p)+" ›"):identity(p);
          const record=elem("tr","",...[timing(p),key,actual(p),rest(p),reserve(p)].map(v=>elem("td","",v)));
          record.dataset.ref=ref;
          record.dataset.revision=p.revision;
          tableRows.append(record);
        }
        const table=elem("table","",elem("thead","",elem("tr","",...["日期","动作 / 工作组","完成","实际休息","余力"].map(v=>elem("th","",v)))),tableRows);
        details.append(table);
      };
      details.addEventListener("toggle",populate);
    }

    function drawWeek(graph,rows) {
      const aligned=mode==="aligned";
      if(indexed)rows=[...rows].sort((a,b)=>a.order_index[mode]-b.order_index[mode]);
      const controls=div("hz-toggle hz-glass");
      for(const [value,label] of [["last","比上次"],["aligned","比上周同期"]]){
        const change=button("",label,()=>{
          if(mode===value)return;
          mode=value;render();body.querySelector('.hz-toggle [aria-pressed="true"]').focus({preventScroll:true});
        },label);
        change.setAttribute("aria-pressed",String(value===mode));controls.append(change);
      }
      const positions=new Set(rows.map(group)),units=new Set(rows.map(r=>r.unit));
      graph.append(div("hz-between hz-control-line",strong((positions.size===1?group(rows[0]):"工作组")+(units.size===1?" · "+rows[0].unit:"")),controls));
      const scales=new Map();
      const labels=rows.map(r=>{
        const pair=r[mode];
        scales.set(r.unit,Math.max(scales.get(r.unit)||0,pair.before||0,pair.after||0));
        if(annotated&&aligned){
          const n=new Set(r.sessions).size;
          if(scoped)return ["上周同期纳入 "+pair.sizes[0]+" 场",
            "本周"+(n!==pair.sizes[1]?"实记 "+n+" 场，":"")+"纳入 "+pair.sizes[1]+" 场"];
          return ["上周同期可比 "+pair.sizes[0]+" 场",
            "本周"+(n!==pair.sizes[1]?"实记 "+n+" 场，":"")+"可比 "+pair.sizes[1]+" 场"];
        }
        if(aligned)return ["上周同期 "+pair.sizes[0]+" 场","本周 "+pair.sizes[1]+" 场"];
        if(pair.tied)return ["同刻实记",timing(point(pair.tied_refs[0]))];
        const [a,b]=pair.refs.map(point);
        if(!b)return ["无参照","本次 "+day(a.date)];
        return ["上次 "+(a.date===b.date?timing(a):day(a.date)),"本次 "+(a.date===b.date?timing(b):day(b.date))];
      });
      const shared=new Set(labels.map(x=>x.join("|"))).size===1;
      const legend=([a,b])=>div("hz-legend",span("hz-prev",a),span("hz-latest",b));
      if(scoped&&scope.week_table?.length&&(!aligned||scope.parallel_medians)){
        const byId=new Map(rows.map((r,i)=>[r.series_id,{row:r,endpoints:labels[i]}]));
        const order=scope.week_table.map(id=>byId.get(id));
        const first=order[0].row;
        const groups=div("hz-rep-table",strong(first.name+" · "+first.load));
        if(shared)groups.append(legend(labels[0]));
        const reasons=[...new Set(rows.map(row=>row.last.reason).filter(Boolean))];
        if(aligned){
          const series=first.aligned;
          groups.append(div("hz-note hz-dates","各期中位数 · "+
            series.windows.map(([a],i)=>day(a)+" 至 "+day(series.through[i])).join(" 对 ")));
        }else if(reasons.length)groups.append(div("hz-note hz-barrier",
          "只核对记录值，未确认同条件变化。"+reasons.join("。")));
        const heading=div("hz-rep-line hz-note",span("","组位"),span("",aligned?"上周":"上次"),
          span("",aligned?"本周":"本次"),span("",aligned?"中位数":"记录值"));
        groups.append(heading);
        for(const {row,endpoints} of order){
          const pair=row[mode];
          const [old,now]=endpoints;
          const delta=aligned?"分开看":pair.record_change.replace(/^记录值/,"");
          const details=aligned?scope.notes.aligned:[pair.record_change,pair.reason,row.context].filter(Boolean).join("。");
          const prior=aligned?pair.before:pair.display_before;
          const label=[row.name,group(row),row.load,old+" "+show(prior,row.unit),
            now+" "+show(pair.after,row.unit),details].join(" · ");
          if(!shared)groups.append(legend(endpoints));
          const item=evidence("hz-week-row hz-rep-line",label,pair.refs,details,
            span("",group(row)),span("",prior),strong(pair.after),span("",delta+" ›"));
          item.classList.toggle("hz-change",!aligned&&pair.recorded_delta!==0);
          groups.append(item);
          if(aligned)continue;
          if(row.context)groups.append(div("hz-condition",row.context));
          if(row.followup&&!scope.followup_focus)groups.append(evidence("hz-question",
            "上次关注 · "+row.name+" "+group(row),row.followup.refs,row.followup.note,row.followup.note+" ›"));
        }
        graph.append(groups);
        return;
      }
      if(shared&&(!indexed||aligned||rows.some(r=>r.last.delta!=null)))graph.append(legend(labels[0]));
      if(aligned){
        const dates=rows[0].aligned.windows;
        graph.append(div("hz-note hz-dates","各期中位数 · "+dates.map(([a],i)=>day(a)+" 至 "+day(rows[0].aligned.through[i])).join(" 对 ")));
      }
      const count=indexed?rows.filter(r=>r.fold[mode]).length:0;
      const others=count?elem("details","hz-held",elem("summary","","其余 "+count+" 个持平组")):null;
      const plot=graph;
      if(others){
        others.open=openedRows.has(scope);
        others.addEventListener("toggle",()=>{
          if(others.isConnected)others.open?openedRows.add(scope):openedRows.delete(scope);
        });
      }
      for(const [i,r] of rows.entries()){
        graph=others&&r.fold[mode]?others:plot;
        const pair=r[mode];
        if(pair.tied){
          if(!shared)graph.append(legend(labels[i]));
          const readings=pair.tied_refs.map(point).sort((a,b)=>a.value-b.value).map(actual);
          const note="同刻记录 "+readings.join("、")+"，先后不明，不判升降";
          const label=r.label+" · "+r.load;
          graph.append(evidence("hz-question",label+"，"+note,pair.tied_refs,note,
            strong(label),div("",note+" ›")));
          continue;
        }
        const omitted=aligned?r.refs.filter(id=>!pair.refs.includes(id)):[];
        const refs=omitted.length?[...pair.refs,...omitted]:pair.evidence_refs||(pair.refs.length?pair.refs:r.refs);
        const delta=signed(pair.delta,r.unit);
        const note=pair.reason||(pair.delta!=null?"":
          scoped?(aligned?pair.before==null||pair.after==null?"有期间缺少中位数样本":
            "两期各自统计，条件或记录连续性不足，不比较中位数":"缺相邻同条件记录"):
          "缺少连续、可比的"+(aligned?"同期样本":"上次记录"));
        const [previous,latest]=labels[i];
        if(indexed&&pair.delta==null&&!aligned){
          // Ineligible endpoints are separate observations, never a zero or a delta.
          const first=pair.previous_load!=null?
            previous+" · "+pair.previous_load+" · "+show(pair.display_before,r.unit):
            (refs.length===1?"暂无上次记录":"上次未能唯一对应");
          const second=latest+" · "+r.load+" · "+show(pair.after,r.unit);
          const change=pair.record_change?pair.record_change+"，不判同条件变化":"分开看";
          const label=[r.name+" "+group(r),first,second,note,change].join("，");
          const entry=evidence("hz-week-row hz-parallel",label,refs,"",
            span("hz-between",strong(r.name+" "+group(r)),span("hz-more",change+" ›")),
            span("hz-reading",first),span("hz-reading",second),span("hz-barrier",note));
          entry.dataset.row=i;
          graph.append(entry);
          if(r.context)graph.append(div("hz-condition",r.context));
          if(r.followup&&!scope.followup_focus)
            graph.append(evidence("hz-question","上次关注 · "+r.name+" "+group(r),r.followup.refs,r.followup.note,r.followup.note+" ›"));
          continue;
        }
        const alignedValue=n=>indexed&&aligned&&n==null?(scoped?"暂无中位数":"无可比中位数"):show(n,r.unit);
        const label=r.name+" "+group(r)+" "+r.load+"，"+previous+" "+alignedValue(pair.before)+"，"+latest+" "+alignedValue(pair.after)+"，"+delta;
        const name=legacy?span("hz-row-label",strong(r.name),span("hz-note",(positions.size===1?"":group(r)+" · ")+r.load)):
          span("hz-row-label",strong(r.label),span("hz-note",r.load));
        const bars=span("hz-bars");
        const scale=scales.get(r.unit);
        for(const [k,n] of [pair.before,pair.after].entries()){
          const bar=span("hz-bar "+(k?"current":"previous"));
          bar.dataset.value=n??"";bar.style.width=(!pair.descriptive&&n!=null&&scale>0?100*n/scale:0)+"%";
          bars.append(span("hz-bar-line",bar,span("hz-num",n??"—")));
        }
        if(pair.descriptive&&pair.previous_load!==r.load)graph.append(div("hz-note","上次实记 "+pair.previous_load+"，本次 "+r.load));
        if(!shared)graph.append(legend(labels[i]));
        const detail=aligned?pair.windows.map(([a,b])=>a+" 至 "+b+"（不含）").join("，")+
          (omitted.length?"。另列本周未计入中位数的实记 "+omitted.length+" 组":"")+
          (scoped&&note?"。"+note:""):"";
        const item=evidence("hz-week-row",label,refs,detail||note,name,bars,span("hz-delta"+(pair.delta < 0?" fall":""),delta+" ›"));
        item.dataset.row=i;graph.append(item);
        if(!legacy&&!indexed&&aligned&&!r.last.tied&&r.last.delta * r.aligned.delta >= 0)
          graph.append(div("hz-note hz-compare",comparison(r)));
        if(r.context)graph.append(div("hz-condition",r.context));
        if(note)graph.append(div("hz-note hz-barrier",note));
        if((!indexed||!aligned)&&r.followup && (r.followup.status!=="observed_level" || r.followup.refs.length===2)){
          graph.append(evidence("hz-question","上次关注 · "+r.name+" "+group(r),r.followup.refs,r.followup.note,r.followup.note+" ›"));
        }
      }
      if(others)plot.append(others);
    }

    function drawTables(graph){
      // Keep the signed session grouping, including excluded sets. Repeated or
      // different group positions are labelled in-place, never filled with 0.
      const tables=scope.tables;
      const initial=selectedTables.get(scope)||tables.find(t=>
        t.rows.some(row=>row.refs.some(ref=>scope.action_refs?.includes(ref))))||tables[0];
      const tabs=div("hz-exercises");
      const content=div("hz-exercise-table");
      content.setAttribute("aria-live","polite");
      function choose(table){
        selectedTables.set(scope,table);
        [...tabs.children].forEach((btn,i)=>btn.setAttribute("aria-pressed",String(tables[i]===table)));
        const rows=table.rows;
        const units=new Set(rows.flatMap(row=>row.refs.map(ref=>point(ref).unit)));
        const loads=new Set(rows.flatMap(row=>row.loads));
        const uniform=loads.size===1,oneUnit=units.size===1;
        const title=[table.name,uniform?[...loads][0]:null,oneUnit?"单位 "+[...units][0]:null].filter(Boolean).join(" · ");
        content.replaceChildren(strong(title));
        const changes=scoped&&table.delta&&table.changes;
        const message=(table.show_changes?"":table.note)+(changes?"":table.changes||"");
        if(message)content.append(div("hz-table-note",message));
        const common=rows.every(row=>String(row.positions)===String(rows[0].positions));
        const together=common&&rows[0].positions.length<=4;
        const hasTotal=rows.some(row=>row.total!=null&&row.refs.length>1);
        const slots=rows[0].positions.length+Number(hasTotal);
        const name=position=>position?"第 "+position+" 组":"组位待核对";
        if(together){
          content.classList.add("hz-uniform");
          content.style.setProperty("--columns",slots);
          const header=div("hz-day-head",span("","日期"));
          rows[0].positions.forEach((pos,n,all)=>{
            const edge=all.length>1&&rows.every(row=>row.total!=null&&row.planned)&&(n===0||n===all.length-1);
            const label=edge?(n===0?"首组":"末组 "+pos):name(pos);
            header.append(span("",label));
          });
          if(hasTotal)header.append(span("","合计"));
          content.append(header);
        }else content.classList.remove("hz-uniform");
        if(changes){
          const compare=div("hz-slot-change",span("hz-note","首场至末场 · 次"));
          table.delta.forEach((delta,i)=>{
            const label=name(rows[0].positions[i]);
            const key=documentView&&table.delta_facts[i];
            const refs=key?view.facts[key].refs:[rows[0].refs[i],rows.at(-1).refs[i]];
            const diff=signed(delta,"次");
            const text=table.name+" · "+label+" · 首场至末场 "+diff;
            if(key)compare.append(factButton("hz-slot-compare",key,text,[span("",label),strong(diff+" ›")]));
            else compare.append(evidence("hz-slot-compare",text,refs,table.note,
              span("",label),strong(diff+" ›")));
          });
          content.append(compare);
        }
        const uniqueDays=new Set(rows.map(row=>row.date)).size===rows.length;
        for(const row of rows){
          const when=uniqueDays?day(row.date):timing(point(row.refs[0]));
          const dayLabel=span("hz-day-label",strong(when),span("hz-note","余力"));
          const strip=div("hz-day-row",dayLabel);
          const rowLoads=new Set(row.loads);
          const same=rowLoads.size===1;
          const dayLoad=same?[...rowLoads][0]:null;
          const devices=new Set(row.refs.map(ref=>point(ref).device_label).filter(Boolean));
          const rowConditions=[...devices,!uniform&&same?dayLoad:null].filter(Boolean);
          if(rowConditions.length)content.append(div("hz-day-load",rowConditions.join(" · ")));
          row.refs.forEach((ref,i)=>{
            const p=point(ref);
            const value=oneUnit&&!p.actual_label?p.value??"—":actual(p);
            const label=timing(p)+" · "+identity(p)+" · "+actual(p)+" · 自报余力 "+reserve(p);
            const cell=evidence("hz-day-set",label,[ref],p.status||"",
              span("hz-day-position",name(row.positions[i])),
              devices.size>1?span("hz-note",p.device_label):null,
              same?null:span("hz-note",p.load),strong(value),span("hz-reserve",span("hz-day-position","余力 "),reserve(p)));
            cell.dataset.ref=ref;
            cell.dataset.revision=p.revision;
            strip.append(cell);
          });
          if(hasTotal&&row.total!=null){
            const label=when+" · "+table.name+" · "+dayLoad+" · "+(row.planned?"":"已记录的 ")+row.refs.length+" 组合计 "+row.total+" 次";
            const total=evidence("hz-day-total",label,row.refs,row.reason||"",
              span("hz-day-position","合计"),strong(row.total),span("hz-more","原组 ›"));
            total.dataset.total=row.total;
            strip.append(total);
          }else if(hasTotal)strip.append(span("hz-note hz-empty-total","不合计"));
          content.append(strip);
          if(row.reason){
            const refs=new Set(row.refs);
            for(const r of scope.rows){
              for(const id of row.refs){
                if(r.break_refs?.[id])refs.add(r.break_refs[id]);
                for(const ref of r.break_groups?.[id]||[])refs.add(ref);
              }
            }
            const priority=[...(row.restriction_refs||[]),...(row.break_refs||[])];
            const label=when+" · "+row.reason;
            content.append(priority.length?button("hz-limit",label,
              b=>originals(b,label,[...new Set([...priority,...refs])],"",[],priority),row.reason+" ›"):
              evidence("hz-limit",label,[...refs],row.reason,row.reason+" ›"));
          }
        }
      }
      graph.append(div("hz-caption",icon("chart"),"按动作看每场实绩"));
      if(tables.length>1){
        for(const table of tables)tabs.append(button("hz-exercise",table.name,()=>choose(table),table.name));
        graph.append(tabs);
      }
      graph.append(content);
      choose(initial);
    }

    function drawMonth(graph,all,foot,aside){
      const lines=scope.tracks.map(indices=>indices.map(i=>all[i]));
      // All differing directions, breaks and execution changes remain visible.
      const secondary=new Set();
      if(!legacy&&lines.length>4){
        lines.forEach((line,i)=>{
          if(i&&line.every(r=>r.direction==="level"&&!r.context&&!r.followup&&
               !r.ambiguous.length&&!Object.keys(r.breaks).length))secondary.add(i);
        });
      }
      const rows=lines.map(group=>group[0]);
      const units=new Set(rows.map(r=>r.unit));
      const refs=[...new Set(all.flatMap(r=>r.refs.concat(r.attempt_refs||[])))];
      const sessions=new Map();
      for(const ref of refs){
        const p=point(ref);
        const slot=sessions.get(p.session_id)||{date:p.date,time:p.local_time,at:Date.parse(p.occurred_at),refs:[]};
        if(Date.parse(p.occurred_at) < slot.at){
          slot.at=Date.parse(p.occurred_at);
          if(!legacy){slot.time=p.local_time;slot.date=p.date;}
        }
        slot.refs.push(ref);sessions.set(p.session_id,slot);
      }
      const slots=[...sessions.values()].sort((a,b)=>a.at-b.at);
      const perDate=new Set(slots.map(s=>s.date)).size===slots.length;
      const labels=slots.map(s=>perDate?Number(s.date.slice(-2))+" 日":day(s.date)+" "+s.time);
      const scales=new Map();
      for(const ref of refs){
        const p=point(ref);
        if(p.completion_state!=="aborted")scales.set(p.unit,Math.max(scales.get(p.unit)||0,p.value||0));
      }

      const tracks=rows.map(row=>{
        const track=new Map();
        for(const ref of row.refs.concat(row.attempt_refs||[])){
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
      const dayPanel=div("hz-day-panel");
      dayPanel.setAttribute("aria-live","polite");
      selectedText.setAttribute("aria-live","polite");
      const monthCard=body.querySelector(".hz-body-facts .hz-pair");
      const saved=slots.findIndex(s=>point(s.refs[0]).session_id===selectedSessions.get(scope));
      // A tie cannot be resolved by the order of UUIDs in a frozen array.
      const tied=scope.latest_tied_refs??all.flatMap(r=>r.last.tied_refs||[]);
      const tiedIds=new Set(tied.map(id=>point(id).session_id));
      const hasTie=scope.latest_tied_refs?tied.length>0:tiedIds.has(point(slots.at(-1).refs[0]).session_id);
      const latest=hasTie?-1:slots.length-1;
      let selected=saved>=0?saved:latest;
      function dateFacts(slot,when,clicked){
        dayPanel.replaceChildren();
        if(monthCard){
          monthCard.classList.toggle("hz-pair",!clicked);
          monthCard.classList.toggle("hz-month-summary",clicked);
        }
        if(!clicked)return;
        const dayRows=all.flatMap(r=>(r.evidence||[]).filter(e=>slot.refs.includes(e.refs.at(-1))));
        const notes=[...new Set(dayRows.map(e=>e.note).filter(Boolean))];
        const refs=[...new Set([...dayRows.flatMap(e=>e.refs),...slot.refs])];
        const summaryRows=new Set();
        const pairText=new Set();
        for(const row of dayRows){
          if(row.refs.length!==2)continue;
          const [p,q]=row.refs.map(point);
          const when=x=>p.date===q.date?timing(x):day(x.date);
          const value=x=>when(x)+" "+show(x.value,x.unit);
          pairText.add(q.exercise+" "+group({position:q.set_position})+" · "+value(p)+" → "+value(q));
        }
        for(const ref of refs){
          const p=point(ref),night=sleep[p.night];
          if(p.review_night)summaryRows.add(p.review_night.reading);
          if(night)summaryRows.add(day(p.date)+" 主睡眠 "+hours(night.minutes)+"（"+night.minutes+" 分钟）");
          for(const o of p.observations||[])summaryRows.add(day(p.date)+" "+reading(o));
        }
        if(!notes.length&&!pairText.size){
          notes.push("这场缺少可比较的前后记录，单次观测仅供查看。");
        }
        const title=when+" · "+(scope.body_label||"身体记录");
        const extra=div("hz-day-copy",...[...summaryRows].map(s=>div("hz-measure",s)));
        for(const note of notes)extra.append(div("hz-note",note));
        for(const text of pairText)extra.append(div("hz-change",text));
        dayPanel.append(evidence("hz-pair hz-day-body","看依据 · "+title,refs,
            [...summaryRows,...notes].join("。"),
            span("hz-between",strong(title),span("hz-more","看依据 ›")),extra),
          button("hz-back-month","返回全月",()=>{
            choose(latest);
            const target=monthCard||body.querySelector(".hz-headline");
            if(!monthCard)target.tabIndex=-1;
            target.focus({preventScroll:true});
            target.scrollIntoView({block:"center"});
          },"返回全月"));
      }
      const choose=(i,clicked=false)=>{
        selected=i;
        selectors.forEach((b,j)=>b.setAttribute("aria-pressed",String(i===j)));
        if(i===-1){
          const notice="末次同刻，先后不明";
          selectedSessions.delete(scope);
          summary.replaceChildren(strong(notice),
            evidence("hz-more",notice,tied,notice,"查看 "+tied.length+" 条记录 ›"));
          selectedText.replaceChildren();
          selectedText.removeAttribute("aria-label");
          dateFacts(null,null,false);
          return;
        }
        const slot=slots[i], values=slot.refs.map(point);
        const prev=all.flatMap(r=>r.pairs).filter(pair=>slot.refs.includes(pair[1]));
        const notes=[...new Set(prev.filter(([a,b])=>point(a).value!==point(b).value).map(([a,b])=>show(point(a).value,point(a).unit)+" → "+show(point(b).value,point(b).unit)))];
        const nights=[...new Set(values.map(p=>p.night).filter(Boolean))];
        const detail=values.map(p=>p.exercise+" "+group({position:p.set_position})+" "+show(p.value,p.unit)).join("，");
        const paired=nights.length===1?sleep[nights[0]]:null;
        const note=legacy&&notes.length?notes.join("、")+" · 练前睡眠 "+(paired?show(paired.minutes,"分钟"):"无法配对"):detail;
        const label=day(slot.date)+" · "+slot.refs.length+" 组";
        const groupLabel=(perDate?"看当天 ":"看本场 ")+slot.refs.length+" 组";
        summary.replaceChildren(strong(day(slot.date)+(perDate?"":" "+slot.time)), evidence("hz-more",groupLabel,slot.refs,note,groupLabel+" ›"));
        if(!legacy){
          if(clicked)selectedSessions.set(scope,point(slot.refs[0]).session_id);
          else selectedSessions.delete(scope);
          dateFacts(slot,day(slot.date)+(perDate?"":" "+slot.time),clicked);
        } else if(clicked){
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
        selectedText.textContent=clicked&&legacy?detail:"";
        selectedText.setAttribute("aria-label",label+"，"+detail+"，"+note);
      };
      const hasSleep=refs.some(ref=>point(ref).night);
      // Paginate complete session columns. A cell never mixes two tasks.
      const renderPage=(from,width,until=slots.length)=>{
        const panel=div("hz-matrix");
        // Keep the last page at the same scale and width as the first.
        panel.style.setProperty("--cols",Math.min(width,slots.length));
        const key=div("hz-side-label");
        rows.forEach((r,n)=>key.append(span("hz-cell-key"+(n===0?" first":"")+(secondary.has(n)?" hz-secondary":""),trackKey(n))));
        key.append(span("hz-note","日期"));
        if(hasSleep)key.append(span("hz-night","睡眠"));
        panel.append(key);
        for(let i=from;i < Math.min(from+width,until);i++){
          const slot=slots[i];
          const cells=[];
          const descriptions=[];
          rows.forEach((r,n)=>{
            const ids=tracks[n].get(point(slot.refs[0]).session_id)||[];
            const pts=ids.map(point);
            const aborted=pts.some(p=>p.completion_state==="aborted");
            const val=!aborted&&pts.length===1?pts[0].value:null;
            const printed=pts.length>1?pts.map(p=>p.value??"—").join(" / "):(val??"—");
            const stop=ids.some(id=>r.breaks[id]||r.ambiguous.includes(id));
            const peak=r.peaks.some(id=>ids.includes(id))&&r.peaks.length < r.refs.length;
            const cell=span("hz-cell"+(stop?" stop":"")+(secondary.has(n)?" hz-secondary":""));
            if(aborted){
              cell.classList.add("hz-stopped");
              cell.append(span("hz-stop-label","中止"));
            }else if(n===0){
              const bar=span("hz-pillar"+(peak?" high":""));
              bar.dataset.value=val??"";
              bar.style.height=(val!=null&&scales.get(r.unit)>0?val/scales.get(r.unit)*100:0)+"%";
              bar.append(span("hz-column-number",peak?span("hz-peak","高"):null,printed));
              cell.append(span("hz-well",bar));
            } else cell.append(span("hz-cell-value",printed));
            cells.push(cell);
            descriptions.push(lines[n].map(r=>r.name+group(r)).join("、")+(aborted?" "+pts.map(p=>actual(p)+" "+p.status).join("、"):" 各 "+printed+" "+r.unit+(stop?"，分段":"")));
          });
          const nights=[...new Set(slot.refs.map(ref=>point(ref).night).filter(Boolean))];
          const duration=nights.length===1?sleep[nights[0]]?.minutes:null;
          const text=labels[i]+"，"+descriptions.join("，")+(hasSleep?"，主睡眠 "+show(duration,"分钟"):"");
          const col=button("hz-session",text,b=>{
            choose(i,true);
            if(slot.refs.some(ref=>point(ref).completion_state==="aborted"))
              originals(b,day(slot.date)+" · 中止记录",slot.refs,text);
          },...cells,annotated&&!perDate?span("hz-date",day(slot.date),elem("br",""),slot.time):span("hz-date",labels[i]),
                    hasSleep?span("hz-night",duration==null?"—":hours(duration)):null);
          col.dataset.date=slot.date;col.dataset.session=point(slot.refs[0]).session_id;
          selectors.push(col);panel.append(col);
        }
        return panel;
      };
      const heading=div("hz-matrix-names");
      if(secondary.size){
        const count=[...secondary].reduce((total,i)=>total+lines[i].length,0);
        const label="另有 "+count+" 项末次持平";
        const toggle=button("hz-expand",label,b=>{
          const open=graph.classList.toggle("hz-expanded");
          b.setAttribute("aria-expanded",String(open));
          b.textContent=label+(open?" · 收起":" · 展开");
        },label+" · 展开");
        toggle.setAttribute("aria-expanded","false");
        heading.append(toggle);
      }
      rows.forEach((r,i)=>{
        const change=r.course;
        const title=trackKey(i)+"　"+lines[i].map(r=>legacy?r.name:r.label).join("、")+(lines[i].length>1?"（各自）":"")+
          (legacy&&(repeated||new Set(rows.map(group)).size>1)?" "+group(r):"")+(units.size>1?" · "+r.unit:"");
        const load=lines[i].map(x=>x.load).join("、");
        heading.append(evidence("hz-track"+(secondary.has(i)?" hz-secondary":""),title+" · "+load+" · "+change,lines[i].flatMap(r=>r.refs),title+"，"+change,
          span("",title),legacy&&lines[i].length>1?null:span("hz-note",load),
          span("hz-series-course",legacy&&lines[i].length>1?"原组 ›":change+" ›")));
        for(const row of lines[i])if(row.context){
          heading.append(div("hz-condition",(lines[i].length>1?row.label+" · ":"")+row.context));
        }
      });
      graph.append(heading);
      const columns=div("hz-pages");
      const layout=()=>{
        const rem=parseFloat(getComputedStyle(root).fontSize);
        const cell=Math.max(44,rem*(perDate?2.78:4.25));
        const count=Math.max(1,Math.min(8,Math.floor((graph.clientWidth-4.15*rem)/cell)));
        if(columns.dataset.count===String(count))return;
        columns.dataset.count=count;
        const focused=selectors.indexOf(document.activeElement);
        const expanded=!!columns.querySelector("details[open]");
        columns.replaceChildren();selectors.length=0;
        const list=[];
        if(!current||slots.length<=count)
          for(let i=0;i < slots.length;i+=count)list.push(renderPage(i,count));
        if(current&&slots.length>count){
          const start=Math.max(0,slots.length-count);
          const earlier=elem("details","hz-all-dates",elem("summary","","从起点查看前 "+start+" 场"));
          // Use a complete last panel, including the start of the latest run.
          // The DOM retains chronological order for keyboard and screen readers.
          selectors.length=0;
          for(let offset=0;offset < start;offset+=count)
            earlier.append(renderPage(offset,count,Math.min(start,offset+count)));
          columns.append(earlier,renderPage(start,count));
          earlier.open=expanded||(selected>=0&&selected < start);
          earlier.addEventListener("toggle",()=>{
            earlier.firstChild.textContent=(earlier.open?"收起":"从起点查看")+"前 "+start+" 场";
            if(earlier.isConnected&&!earlier.open&&selected>=0&&selected < start)choose(latest);
          });
        }else if(list.length>2){
          const middleCount=slots.length-count-list.at(-1).childElementCount+1;
          const more=elem("details","hz-all-dates",elem("summary","","展开中间 "+middleCount+" 场"));
          more.append(...list.slice(1,-1)); columns.append(list[0],more,list.at(-1));
          more.open=expanded||more.contains(selectors[selected]);
          more.addEventListener("toggle",()=>{
            if(!legacy)more.firstChild.textContent=(more.open?"收起":"展开")+"中间 "+middleCount+" 场";
            if(more.isConnected&&!more.open&&more.contains(selectors[selected]))choose(latest);
          });
        } else columns.append(...list);
        if(selected>=0&&summary.childElementCount)selectors[selected].setAttribute("aria-pressed","true");
        else choose(selected,saved>=0);
        if(focused>=0)selectors[focused].focus({preventScroll:true});
      };
      graph.append(columns,summary,selectedText,dayPanel);
      for(const r of all) if(r.followup && r.followup.status!=="observed_level"){
        graph.append(evidence("hz-question","上次关注 · "+r.name+" "+group(r),r.followup.refs,
          r.followup.note,r.name+" "+group(r)+" · "+r.followup.note+" ›"));
      }
      for (const r of rows) for(const [ref,reason] of Object.entries(r.breaks)){
        if(latest===-1&&tied.includes(ref)&&!point(ref).status)continue;
        const previous=r.break_refs?.[ref];
        const sources=r.break_groups?.[ref]||(previous?[previous,ref]:[ref]);
        const text=day(point(ref).date)+" "+r.label+(annotated?" "+actual(point(ref)):"")+" · "+reason;
        graph.append(evidence("hz-question",text,sources,reason,text+"，分开看 ›"));
      }
      const middle=elem("details","hz-median",elem("summary","","月代表值与历史参照"));
      for(const row of all){
        const a=row.aligned;
        if(!a.refs.length)continue;
        const label=row.name+" "+group(row)+" · "+row.load;
        const historical=a.refs.map(point).filter(p=>p.date < view.start);
        const earlier=historical.length?"历史 "+day(historical[0].date)+" 至 "+day(historical.at(-1).date):"历史";
        const size=annotated&&row.last.tied?"仅描述实记 "+a.sizes[1]:a.sizes[1];
        const reference=n=>indexed&&n==null?"无可比中位数":show(n,row.unit);
        const note=earlier+" · "+a.sizes[0]+" 场 "+reference(a.before)+" → 本月 "+size+" 场 "+reference(a.after)+"，"+signed(a.delta,row.unit);
        const end=point(row.refs.at(-1));
        const limit=row.not_sustained&&!row.last.tied?"。升幅未维持到末次（"+show(end.value,row.unit)+"）":"";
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
        const counts=s.sessions+" 场"+(s.work_sets!=null?" · "+s.work_sets+" 组":"");
        const label=s.label+" · "+counts+" · "+day(s.dates[0])+" 至 "+day(s.dates.at(-1));
        const choose=button("hz-area",label,el=>{
          scope=s;
          for(const b of areas.children)b.setAttribute("aria-pressed",String(b===el));
          render();
        },legacy?strong(label):strong(s.label+" · "+counts),legacy?span("",s.titles[mode]):null);
        choose.setAttribute("aria-pressed",String(s===scope));areas.append(choose);
      }
    }
    const overview=overviewCard();
    if(overview)root.replaceChildren(overview,areas,body,panel);
    else root.replaceChildren(areas,body,panel);
    render();
  }
  async function unpack(root) {
    if(root.dataset.hzLoading)return;
    root.dataset.hzLoading="1";
    const key=root.hasAttribute("data-hz-report-id-pending")?"data-hz-report-id":"data-hz-fact-preview";
    const id=root.getAttribute(key+"-pending");
    try {
      const bytes=Uint8Array.from(atob(root.dataset.hzGzip),c=>c.charCodeAt(0));
      const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
      const text=await new Response(stream).text();
      if(!root.isConnected||root.getAttribute(key+"-pending")!==id)return;
      root.dataset.hzView=text;
      delete root.dataset.hzGzip;
      mount(root);
      root.setAttribute(key,id);
      root.removeAttribute(key+"-pending");
    } catch {
      const fallback=Uint8Array.from(atob(root.dataset.hzSummary||""),c=>c.charCodeAt(0));
      const lines=new TextDecoder().decode(fallback).split("\n").filter(Boolean);
      root.replaceChildren(div("hz-sheet",strong("当前浏览器未能展开大型图表。"),
        ...lines.map(s=>div("hz-note",s)),
        div("hz-note","可展开下方的签发原文与关键记录，或下载原件。")));
      if(root.dataset.hzOrigins){
        const raw=Uint8Array.from(atob(root.dataset.hzOrigins),c=>c.charCodeAt(0));
        const origins=elem("details","hz-values",elem("summary","","逐项核对签发原组与修订"));
        for(const [ref,revision,label] of JSON.parse(new TextDecoder().decode(raw))){
          const entry=div("hz-proof-row",label,div("hz-source","修订 "+revision+" · "+ref));
          entry.dataset.ref=ref;entry.dataset.revision=revision;
          origins.append(entry);
        }
        root.append(origins);
      }
      root.dataset.hzFallback="text";
    }
  }
  for (const root of document.querySelectorAll(".hz-decisions[data-hz-view]")) mount(root);
  for (const root of document.querySelectorAll(".hz-decisions[data-hz-gzip]")) unpack(root);
})();
