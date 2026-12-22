/* Local Streamlit v1 component. All facts are acknowledged by TrainingService. */
(() => {
  'use strict';
  const app = document.getElementById('app');
  app.dataset.testid = 'strength-app';
  const systemTheme=window.matchMedia?.('(prefers-color-scheme: dark)');
  let appearance={};
  function setAppearance(value) {
    appearance=value||{};
    const theme=['light','dark'].includes(appearance.theme)?appearance.theme:
      systemTheme?.matches?'dark':'light';
    if(document.documentElement){
      document.documentElement.dataset.theme=theme;
      document.documentElement.dataset.material=appearance.material==='solid'?'solid':'glass';
    }
  }
  systemTheme?.addEventListener?.('change',()=>setAppearance(appearance));
  const icons = {
    moon:'M19 14a8 8 0 1 1-9-10 8 8 0 0 0 9 10ZM19 2v6M16 5h6',
    flag:'M5 21V4M5 5q3-3 7-1t7 0v10q-4 2-7 0t-7 1',
    back:'M15 18l-6-6 6-6', close:'M6 6l12 12M18 6L6 18', plus:'M12 5v14M5 12h14',
    check:'M5 12l4 4L19 6', more:'M5 12h.01M12 12h.01M19 12h.01',
    next:'M9 6l6 6-6 6', search:'M21 21l-4.4-4.4M19 10.5a8.5 8.5 0 1 1-17 0 8.5 8.5 0 0 1 17 0',
    dumbbell:'M6 5v14M3 8v8M18 5v14M21 8v8M6 12h12',
    clock:'M12 8v4l3 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
    note:'M8 6h12v15H4V6h4M9 3h6v5H9zM8 12h8M8 16h6',
    history:'M3 3v6h6M3.5 9a9 9 0 1 1 .2 7M12 7v5l3 2',
    settings:'M4 6h16M7 3v6M4 18h16M17 15v6M4 12h16M12 9v6',
    copy:'M9 9h12v12H9zM15 9V3H3v12h6', trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',
    calendar:'M4 5h16v16H4zM8 3v4M16 3v4M4 10h16', edit:'M4 20l4-1L21 6l-4-4L4 15v5M14 5l4 4',
    star:'M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9z',
    info:'M12 11v6M12 7h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
    undo:'M3 4v6h6M3 10a8 8 0 1 1 3 10', play:'M8 4l12 8-12 8z'
  };
  const I = name => `<svg class="hz-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(icons[name]||icons.info).split(/(?=M)/).filter(Boolean).map(d=>`<path d="${d}"/>`).join('')}</svg>`;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const uid = () => globalThis.crypto?.randomUUID?.() || `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
  const sessionScales={cr10:'CR-10（0–10）',borg6_20:'Borg（6–20）',rir_rpe10:'RIR-RPE（1–10）',Foster_modified_CR10:'Foster 修改 CR-10（回顾整场）'};
  const stateNames = {draft:'草稿',in_progress:'进行中',paused:'已暂停',completed:'已完成',aborted:'已中断',skipped:'已跳过',deleted:'已删除'};
  let snap = {}, receipt = null, scope = '', loaded = false, searchTimer = null, pending = null, notice = null;
  const initialUI = () => ({view:'home',expanded:null,query:'',region:'',equipment:'',catalogView:'all',offset:0,menus:{},collapsed:{},editing:{},drafts:{},start:{name:'',region:'',template_id:''},finish:{},scroll:{}});
  let ui = initialUI();
  let returnView = 'workbench', lastHeight = 0, clockOffset = 0, catalogLoadedAt = 0;
  const st = (type, extra={}) => window.parent.postMessage({isStreamlitMessage:true,type,...extra},'*');
  // A frame can be cloned from another tab (including its sessionStorage).
  // Give new edits a fresh source. Never rewrite somebody else's draft on unload.
  const editor = Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
  let serial=0,storageError='',migrationFailed=false;
  const copies=new Map(), requests=new Map();
  const storeKey = (db=scope) => 'healthzip.strength.v1:'+db;
  const prefix = db => 'healthzip.strength.v2:'+encodeURIComponent(db)+':';
  const requestKey = cmd => prefix(cmd.db_scope)+'pending:'+encodeURIComponent(cmd.id);
  const draftKey = d => prefix(d.db_scope)+'draft:'+JSON.stringify([d.session_uuid,d.form,d.set_id,d.source,d.edit]);
  const slot=(session,set)=>encodeURIComponent(session)+':'+encodeURIComponent(set);
  const forms={rename:'训练名称',notes:'训练备注',finish:'结束反馈'};
  const formSlot=kind=>JSON.stringify([ui.formSessionKey,kind]);
  const commandForm=({action,payload})=>action==='update_session'?
    (Object.hasOwn(payload.changes||{},'notes')?'notes':'rename'):
    ['end_session','revise_session_feedback'].includes(action)?'finish':null;
  const clone = value => JSON.parse(JSON.stringify(value));
  const restorable = value => ['workspace','legacy'].includes(value?.command?.action) ? null : value;
  const sameFile = record => record.draft_scope===(snap.draft_scope??null)&&
    (snap.draft_scope||(record.command?.db_scope||record.db_scope)===scope);
  const staleDraft = (row,d) => d?.dirty&&(d.db_scope!==scope||d.base_revision!==row.revision||d.review);
  function storageIssue(){
    storageError='浏览器无法可靠存取本地记录，可能已满。请勿关闭页面，请先复制输入并检查浏览器存储。';
    const node=app.querySelector('[data-storage-error]');
    if(node){node.hidden=false;node.textContent=storageError;}
    return false;
  }
  function write(key,data){
    const text=JSON.stringify(data);
    localStorage.setItem(key,text);
    if(localStorage.getItem(key)!==text)throw Error('storage write not verified');
  }
  function remove(key){
    if(localStorage.removeItem)localStorage.removeItem(key);
    else localStorage.setItem(key,'');
    if(localStorage.getItem(key))throw Error('storage removal not verified');
  }
  function rememberRequest(p){
    const key=requestKey(p.command),old=JSON.parse(localStorage.getItem(key)||'null');
    if(old){
      if(!sameFile(old)||JSON.stringify(old.command)!==JSON.stringify(p.command))throw Error('request collision');
    }else{
      if(requests.has(key))return false;
      write(key,p);
    }
    requests.set(key,clone(old||p));
    return true;
  }
  function rememberDraft(row,d,editing=false){
    // Each edit gets an immutable key, even within a single source. Write
    // first. If another tab receives a receipt at this instant its removal
    // can only target the exact old key it saw.
    const old=d.source&&copies.get(draftKey(d));
    const fork=!old||old.db_scope!==scope||editing&&!d.source.startsWith(editor+':');
    try{
      if(d.dirty){
        const edit=editor+':'+(++serial);
        const next={...d,session_uuid:current().session_uuid||sid(),set_id:row?.set_uuid,db_scope:scope,
          draft_scope:snap.draft_scope??null,source:fork?edit:d.source,edit,updated:Date.now()};
        write(draftKey(next),next);
        copies.set(draftKey(next),clone(next));
        Object.assign(d,next);
      }
      if(!fork){
        remove(draftKey(old));
        copies.delete(draftKey(old));
      }
      return true;
    }catch(_){return storageIssue();}
  }
  function rememberForm(kind){
    ui.formKeys??={};
    const previous=copies.get(ui.formKeys[formSlot(kind)]);
    const copy={...previous,form:kind,base_revision:ui.formRevisions[kind],
      dirty:true,values:clone(ui[kind]),edited:kind==='finish'?clone(ui.finishEdited||{}):undefined};
    if(rememberDraft(null,copy,true))ui.formKeys[formSlot(kind)]=draftKey(copy);
  }
  // This cache is tab-local. Its drafts and pending fields are v1 projections,
  // never confirmation or permission to recreate missing v2 records.
  function persist(){
    if(!scope||migrationFailed)return false;
    try{
      const page={...ui,format:2,pending:restorable(pending),draft_scope:snap.draft_scope};
      // Key/value stores without key enumeration need a compatibility index.
      if(!localStorage.key){
        page.entries=[...new Set([...(JSON.parse(localStorage.getItem(storeKey())||'{}').entries||[]),
          ...copies.keys(),...requests.keys()])].filter(key=>localStorage.getItem(key));
        if(pending||Object.values(ui.drafts).some(d=>d.dirty))write(storeKey(),page);
      }
      sessionStorage.setItem(storeKey(),JSON.stringify(page));
      return true;
    }catch(_){return storageIssue();}
  }
  function migrate(data,db){
    if(!data||data.format===2)return;
    if(data.draft_scope!=null&&data.draft_scope!==snap.draft_scope)throw Error('draft identity mismatch');
    const draft_scope=snap.draft_scope??null;
    let source;
    for(const [id,d] of Object.entries(data.drafts||{})){
      if(!d.dirty)continue;
      const parts=id.split(':');
      // v1 used a raw colon delimiter. No page selection can prove which
      // side of a second colon belonged to a historical identifier.
      const unassigned=parts.length!==2||!parts[0]||!parts[1]||!Number.isInteger(d.base_revision);
      const copy={...d,db_scope:db,draft_scope,unassigned,
        session_uuid:unassigned?null:parts[0],set_id:unassigned?id:parts[1],
        source:editor+':'+(++serial),updated:Date.now()};
      copy.edit=copy.source;
      write(draftKey(copy),copy);
      copies.set(draftKey(copy),copy);
      if(!unassigned&&copy.set_id===data.pending?.command?.payload?.set_id)source=copy.source;
    }
    const sessions={...data.sessionForms};
    if(data.formSessionKey)sessions[data.formSessionKey]=data;
    for(const [session_uuid,fields] of Object.entries(sessions)){
      for(const form of Object.keys(forms)){
        if(!fields.formDirty?.[form])continue;
        const edit=editor+':'+(++serial);
        const copy={form,session_uuid,draft_scope,db_scope:db,edit,source:edit,updated:Date.now(),
          dirty:true,base_revision:fields.formRevisions?.[form],values:fields[form],edited:fields.finishEdited};
        write(draftKey(copy),copy);copies.set(draftKey(copy),copy);
      }
    }
    const p=restorable(data.pending);
    if(p){
      if(!p.command?.id||p.command.db_scope!==db)throw Error('missing request identity');
      rememberRequest({...p,options:p.options||{},source,draft_scope});
    }
  }
  function restoreNext(preferred){
    const candidates=[...requests.values()].filter(p=>p.command.db_scope===scope);
    const p=candidates.find(p=>p.command.id===preferred)||candidates.sort((a,b)=>a.started-b.started)[0];
    if(!p)return;
    pending={...clone(p),message:'有操作尚未收到回执。请按原编号重试。'};
    const copy=[...copies.values()].filter(d=>d.source===p.source&&d.db_scope===scope)
      .sort((a,b)=>b.updated-a.updated)[0];
    if(copy&&!copy.unassigned)ui.drafts[slot(copy.session_uuid,copy.set_id)]=clone(copy);
  }
  function load(){
    copies.clear(); requests.clear(); storageError=''; migrationFailed=false;
    try{
      const read=(store,key)=>JSON.parse(store.getItem(key)||'null');
      const page=read(sessionStorage,storeKey()),shared=read(localStorage,storeKey());
      if(page||shared){
        const data=page||shared;
        if(data.draft_scope!=null&&data.draft_scope!==snap.draft_scope)throw Error('wrong file');
        ui={...ui,...data,drafts:{},endRequested:false};
      }
      delete ui.pending;
      const index='healthzip.strength.last:'+snap.draft_scope;
      const previous=snap.draft_scope&&localStorage.getItem(index);
      const names=new Set();
      for(const key of new Set([storeKey(),previous])){
        if(!key||!key.startsWith('healthzip.strength.v1:'))continue;
        const db=key.slice('healthzip.strength.v1:'.length);
        const cache=read(localStorage,key),tab=read(sessionStorage,key);
        for(const data of [cache,tab]){
          if(!data||db!==scope&&data.draft_scope!==snap.draft_scope)continue;
          if(data.format!==2){
            // A second v1 tab can still hold the same pre-migration snapshot
            // after the first tab has obtained its receipt.
            if(data===tab&&cache){
              if(JSON.stringify(cache.drafts)===JSON.stringify(tab.drafts)&&
                  JSON.stringify(cache.pending)===JSON.stringify(tab.pending)&&
                  JSON.stringify(cache.sessionForms)===JSON.stringify(tab.sessionForms)&&
                  Object.keys(forms).every(f=>JSON.stringify(cache[f])===JSON.stringify(tab[f])))continue;
              const pending=cache.pending?.command?.id===data.pending?.command?.id?null:data.pending;
              const drafts=Object.fromEntries(Object.entries(data.drafts||{}).filter(([id,d])=>
                JSON.stringify(cache.drafts?.[id])!==JSON.stringify(d)));
              migrate({...data,pending,drafts},db);
            }else migrate(data,db);
          }
          for(const name of data.entries||[])names.add(name);
        }
        if(cache&&cache.format!==2)write(key,{...cache,format:2});
        if(tab&&tab.format!==2)sessionStorage.setItem(key,JSON.stringify({...tab,format:2}));
      }
      for(let i=0;i<localStorage.length;i++){
        const key=localStorage.key(i);
        if(key?.startsWith('healthzip.strength.v2:'))names.add(key);
      }
      for(const key of names){
        const item=read(localStorage,key);
        if(!item||!sameFile(item))continue;
        if(item.command&&key===requestKey(item.command))requests.set(key,item);
        else if(item.dirty&&key===draftKey(item))copies.set(key,item);
      }
      for(const d of [...copies.values()].sort((a,b)=>b.updated-a.updated)){
        if(d.form||d.unassigned)continue;
        const id=slot(d.session_uuid,d.set_id);
        if(d.db_scope===scope&&(ui.drafts[id]?.db_scope!==scope||page?.drafts?.[id]?.edit===d.edit))ui.drafts[id]=clone(d);
        if(snap.draft_scope&&previous===storeKey(d.db_scope)&&!page&&!shared&&!ui.drafts[id]){
          ui.drafts[id]={...clone(d),review:d.db_scope!==scope};
        }
      }
      restoreNext(page?.pending?.command?.id);
      if(snap.draft_scope){
        ui.unverified=[...requests.values()].find(p=>p.command.db_scope!==scope)?.command||ui.unverified;
        localStorage.setItem(index,storeKey());
      }
      const recent=Object.values(ui.drafts)[0];
      if(!page&&recent){ui.view='workbench';ui.session_id=recent.session_uuid;}
    }catch(_){migrationFailed=true;storageIssue();}
  }
  function resize(){const h=Math.max(120,Math.ceil(app.getBoundingClientRect().height)+4);if(Math.abs(h-lastHeight)>1){lastHeight=h;st('streamlit:setFrameHeight',{height:h});}}
  const current = () => snap.session;
  const sid = () => current()?.id;
  const instances = () => (current()?.exercises||[]).filter(x=>!x.deleted_at);
  const sets = inst => (inst.sets||[]).filter(x=>!x.deleted_at);
  const countComplete = inst => sets(inst).filter(x=>x.completion_state==='completed').length;
  const mode = inst => inst.condition?.measurement_mode||inst.exercise?.recording_mode||'repetitions';
  const measureField = inst => ({repetitions:'reps',duration:'duration_s',distance:'distance_m'}[mode(inst)]||'reps');
  const measureLabel = inst => ({repetitions:'次数',duration:'秒数',distance:'距离（米）'}[mode(inst)]||'次数');
  const loadLabel = inst => ({bodyweight_no_external:'外部负荷（可空）',added_load_kg:'额外负重',assistance_setting:'助力',machine_setting:'刻度',plates_per_side_kg:'单边重量',per_dumbbell_kg:'单只重量'}[inst.condition?.load_basis]||'重量');
  const instance = id => instances().find(x=>String(x.id)===String(id));
  const rowById = id => instances().flatMap(x=>sets(x)).find(x=>String(x.set_uuid)===String(id));
  const sessionNotes = s => s?.notes??'';
  const endFeedback = s => s?.feedback?.notes??'';
  const displayName = inst => inst.exercise?.name||inst.exercise?.name_zh||inst.name||'未命名动作';
  const reviewState = () => snap.session_review || {};
  const reviewAction = id => reviewState().review?.actions?.find(item=>String(item.instance_id)===String(id));
  const identity = row => slot(current()?.session_uuid||sid(),row.set_uuid);
  function draft(row){const key=identity(row);let d=ui.drafts[key];if(!d||(!d.dirty&&d.base_revision!==row.revision)){d={base_revision:row.revision,values:{},dirty:false};ui.drafts[key]=d;}return d;}
  function val(row,field){const d=draft(row);return Object.hasOwn(d.values,field)?d.values[field]:(row[field]??'');}
  function saveLocal(row,field,value){
    const d=draft(row);
    if(d.db_scope&&d.db_scope!==scope)d.review=true;
    d.values[field]=value;d.dirty=true;
    return rememberDraft(row,d,true)&&persist();
  }
  const thumbnail = item => {
    const url=item.thumbnail||item.thumbnail_url||item.exercise?.thumbnail;
    return url && /^(data:image\/|blob:|\.\/|\/)/.test(url)?`<img class="thumbnail" src="${esc(url)}" alt="" loading="lazy" onerror="this.outerHTML='<span class=&quot;failure-image&quot;>无图片</span>'">`:`<span class="thumbnail placeholder">${I('dumbbell')}</span>`;
  };
  function attribution(item){const media=(item.media||[]).find(m=>m.media_type==='image'&&m.available);if(!media)return '';const license=typeof media.license==='object'?(media.license?.short_name||media.license?.full_name||'许可详见来源'):(media.license||'许可详见来源');return `<span class="source-note">图：${esc(media.author||'来源未署名')} · ${esc(license)} · 已缩放</span>`;}
  const button = (action,text,cls='secondary',attrs='')=>`<button type="button" class="${cls}" data-action="${action}" ${attrs}>${text}</button>`;
  const back = (action='back')=>button(action,I('back'),'icon','data-control="back" aria-label="返回"');
  function activeSession(s){return s&&!s.deleted_at&&['draft','in_progress','paused'].includes(s.session_status);}
  function date(value,withTime=false){if(!value)return '时间未知';try{return new Intl.DateTimeFormat('zh-CN',{timeZone:snap.timezone_name||snap.timezone||'Asia/Shanghai',year:'numeric',month:'numeric',day:'numeric',...(withTime?{hour:'2-digit',minute:'2-digit'}:{})}).format(new Date(value));}catch(_){return '时间未知';}}
  function elapsed(start,end){if(!start)return '时长未知';const n=(end?new Date(end).getTime():Date.now()+clockOffset)-new Date(start).getTime();if(!Number.isFinite(n)||n<0)return '时长未知';const s=Math.floor(n/1000);return `${String(Math.floor(s/3600)).padStart(2,'0')}:${String(Math.floor(s%3600/60)).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`;}
  function begin(action,payload={},options={}){
    if(pending){notice={kind:'pending',text:'正在等待上一项操作的回执。'};render();return false;}
    if(action==='add_set'||action==='copy_history'){
      const anchor=instance(payload.instance_id)?.append_anchor;
      if(anchor)payload={...payload,append_anchor:anchor};
    }
    const row=rowById(payload.set_id),local=row&&ui.drafts[identity(row)];
    if(['save_set','start_set','cancel_set_start'].includes(action)&&row&&staleDraft(row,local)){
      ui.endRequested=false;
      notice={kind:'error',text:'这组记录已变化。请先对照本地输入和最新记录。'};
      render();return false;
    }
    notice=null;
    const command={id:uid(),action,payload:clone(payload),db_scope:scope};
    return deliver({command,formKey:ui.formKeys?.[formSlot(commandForm(command))],
      source:local?.source,draft_scope:snap.draft_scope??null,options});
  }
  function deliver(p){
    try{
      if(migrationFailed||p.command.db_scope!==scope)throw Error('local storage unavailable');
      p.started=Date.now();
      if(restorable(p)&&!rememberRequest(p)){
        // Another tab may have received the receipt, or the browser may
        // have evicted storage. Neither proves success in this frame.
        requests.delete(requestKey(p.command));
        pending=null;ui.endRequested=false;restoreNext();
        notice={kind:'error',text:`编号 ${p.command.id} 的本地请求已移除，可能已在另一页处理。请刷新核对原记录。`};
        render();return false;
      }
      pending=p;
      if(!persist())throw Error('page not retained');
      st('streamlit:setComponentValue',{value:{...p.command,delivery:Date.now()}});
      render();return true;
    }catch(_){
      storageIssue();ui.endRequested=false;
      notice={kind:'error',text:'本次操作未发出，请先保留输入。'};
      render();return false;
    }
  }
  function retry(){if(pending)deliver(pending);}
  function activateSessionForms(session, reset=false){
    if(!session)return;const key=session.session_uuid||String(session.id);
    ui.sessionForms??={};
    if(ui.formSessionKey!==key||reset){
      if(ui.formSessionKey&&!reset)ui.sessionForms[ui.formSessionKey]={rename:ui.rename,notes:ui.notes,finish:ui.finish,restTarget:ui.restTarget,restExtension:ui.restExtension,formDirty:ui.formDirty,formRevisions:ui.formRevisions,finishEdited:ui.finishEdited,formErrors:ui.formErrors,formReview:ui.formReview};
      const saved=reset?{}:(ui.sessionForms[key]||{});ui.formDirty=saved.formDirty||{};ui.formRevisions=saved.formRevisions||{};ui.finishEdited=saved.finishEdited||{};ui.formErrors=saved.formErrors||{};ui.formReview=saved.formReview||{};ui.rename=saved.rename;ui.notes=saved.notes;ui.finish=saved.finish||{};ui.restTarget=saved.restTarget;ui.restExtension=saved.restExtension;ui.formSessionKey=key;
    }
  }
  function finishReceipt(r){
    if(!pending||r?.id!==pending.command.id||r.action!==pending.command.action||
        r.db_scope&&r.db_scope!==scope)return;
    if(['publication_pending','blocked','unknown'].includes(r.status)){
      pending.message=r.message;persist();return;
    }
    const p=pending,ok=['ok','success','applied','saved'].includes(r.status)||r.success===true;
    if(!ok&&!['error','failed','rejected','conflicted','conflict'].includes(r.status)){
      pending.message='暂时无法确认操作结果，请按原编号重试。';return;
    }
    if(ok&&p.command.action==='save_set'&&
        (r.data?.set_uuid!==p.command.payload.set_id||!Number.isInteger(r.data.revision))){
      pending.message='回执与目标组不符，请按原编号重试。';ui.endRequested=false;return;
    }
    if(ok){
      if(p.command.action==='catalog')catalogLoadedAt=Date.now();
      if(['start_set','cancel_set_start'].includes(p.command.action)){
        const body=p.command.payload,row=rowById(body.set_id),local=row&&ui.drafts[identity(row)];
        // The start receipt acknowledges timing and role only. Inputs can
        // change while waiting, and an intervening edit still needs review.
        if(local?.base_revision===body.base_revision&&(!p.source||local.source===p.source)&&
           !local.review&&r.data?.set_uuid===body.set_id&&
           r.data.revision===row?.revision&&row.revision===body.base_revision+1){
          local.base_revision=row.revision;
          if(body.set_type&&local.values.set_type===body.set_type)delete local.values.set_type;
          local.dirty=Object.keys(local.values).length>0;
          rememberDraft(row,local);
        }
        // Starting work collapses the pretraining panel. Keep the same
        // editable row in view unless the user has moved to another set.
        if(ui.view==='workbench'&&row&&ui.recordSelection?.set===body.set_id&&
           !document.activeElement?.dataset?.set)ui.scrollTo='set-row-'+body.set_id;
        notice={kind:'ok',text:p.command.action==='start_set'?'已记本组开始时刻。完成时再确认实绩。':'已撤销本组开始时刻。输入仍保留。'};
      }
      if(p.command.action==='save_set'){
        const row=rowById(p.command.payload.set_id);if(row){
          const key=identity(row),local=ui.drafts[key],sent={...p.command.payload.changes,...(p.command.payload.correction&&p.command.payload.ended_at?{ended_at:p.command.payload.ended_at}:{})},norm=v=>v==null||v===''?null:String(v);
          if(local&&(!p.source||p.source===local.source)){for(const field of Object.keys(sent)){if(Object.hasOwn(local.values,field)&&norm(local.values[field])===norm(sent[field]))delete local.values[field];}
            local.base_revision=r.data.revision;
            delete local.conflictId;
            local.dirty=Object.keys(local.values).length>0;
            rememberDraft(row,local);
            if(!local.dirty){delete ui.drafts[key];delete ui.editing[row.set_uuid];}else{p.options.keepNewInput=true;if(row.completion_state==='completed')ui.editing[row.set_uuid]=true;}
          }else if(local?.dirty)p.options.keepNewInput=true;
          else delete ui.editing[row.set_uuid];
          delete ui.menus[row.set_uuid];
          // Only an acknowledged completion moves focus. A user who has
          // already picked another input during the save keeps that choice.
          if(ui.view==='workbench'&&p.command.payload.complete&&!p.command.payload.correction&&
             row.completion_state==='completed'&&!ui.endRequested&&!p.options.keepNewInput){
            const focused=document.activeElement?.dataset?.set;
            const {target}=recordChoices();
            if(target&&(!focused||focused===row.set_uuid)){
              chooseRecord(target.inst,target.row);
              ui.expanded=target.inst.id;
              delete ui.collapsed?.[ui.expanded];
              ui.focusSet=target.row.set_uuid;
            }
          }
        }
      }
      if(['start_session','copy_session'].includes(p.command.action)){
        ui.session_id=sid()||r.data?.id;activateSessionForms(current(),true);ui.expanded=null;ui.collapsed={};ui.view='workbench';
        ui.region=p.command.payload.region||'';
        if(p.command.action==='copy_session'){delete ui.copySource;notice={kind:'ok',text:'已复制到今天。每组仍为草稿，核对本次实际后点完成。'};}
      }
      if(p.command.action==='session'){activateSessionForms(current());ui.session_id=sid();if(ui.view==='home'||p.options.openSession)ui.view=activeSession(current())?'workbench':'detail';}
      if(p.command.action==='add_exercises'){delete ui.catalogTarget;ui.view='workbench';const added=instance(r.data?.added_instance_ids?.at(-1));if(added){ui.expanded=added.id;delete ui.collapsed?.[added.id];const row=sets(added)[0];ui.scrollTo=row?`set-row-${row.set_uuid}`:`exercise-card-${added.id}`;ui.focusSet=row?.set_uuid;}}
      if(['add_set','copy_history'].includes(p.command.action)){ui.view='workbench';ui.expanded=p.command.payload.instance_id;const list=sets(instance(ui.expanded)||{});ui.scrollTo=list.length?`set-row-${list.at(-1).set_uuid}`:null;ui.focusSet=list.at(-1)?.set_uuid;delete ui.collapsed?.[ui.expanded];}
      if(['end_session','revise_session_feedback'].includes(p.command.action)){
        ui.endRequested=false;ui.view='detail';
        ui.scrollTo='session-result';
        delete ui.formDirty?.finish; delete ui.formErrors?.finish; delete ui.formReview?.finish;
        ui.finish={}; ui.finishEdited={};
        notice={kind:'ok',text:p.command.action==='revise_session_feedback'
          ? '已更新整场反馈。结束时刻和训练组均未更改。'
          : r.data?.discarded_draft_count
          ? `训练已结束，已放弃 ${r.data.discarded_draft_count} 个未完成组。完成记录已保留。`
          : '训练已结束，实际记录已保留。未完成组仍保持原状态。'};
      }
      if(p.command.action==='delete_session'){ui.view='home';delete ui.deleteSession;ui.undo={event_id:r.event_id||r.data?.event_id||r.data?.last_event_id||p.command.id,entity:'session',id:p.command.payload.session_id,revision:r.data?.revision};}
      if(p.command.action==='delete_set'){ui.undo={event_id:r.event_id||r.data?.event_id||r.data?.last_event_id||p.command.id,entity:'set',id:p.command.payload.set_id,revision:r.data?.revision};}
      if(p.command.action==='undo'){ui.undo=null;}
      if(p.command.action==='update_session'){
        const changes=p.command.payload.changes||{},field=Object.hasOwn(changes,'notes')?'notes':'rename',sent=field==='notes'?changes.notes:changes.name;
        ui.formDirty??={};ui.formRevisions??={};
        if(String(ui[field]??'')===String(sent??'')){delete ui.formDirty[field];if(ui.formErrors)delete ui.formErrors[field];if(ui.formReview)delete ui.formReview[field];}else{ui.formDirty[field]=true;p.options.keepNewInput=true;}
        if(Number.isInteger(r.data?.revision))ui.formRevisions[field]=r.data.revision;
        notice={kind:'ok',text:p.options.keepNewInput?'提交的训练信息已保存；之后输入的内容仍待保存。':'训练信息已保存。'};
      }
      if(p.command.action==='save_set')notice={kind:'ok',text:p.options.keepNewInput?'提交的记录已保存；之后输入的内容仍待保存。':p.command.payload.complete?'本组实际记录已保存。':'草稿已保存，可稍后继续填写。'};
      if(p.command.action==='check_session_review_option'){
        const checked=r.data?.checked_option,body=p.command.payload;
        if(checked&&checked.review_id===body.review_id&&checked.candidate_id===body.candidate_id&&r.data.event_id){
          checkedTrial={key:checkedOption(body, {id:checked.candidate_id}),event:r.data.event_id};
          queueMicrotask(()=>app.querySelector(`[data-action="apply-review-option"][data-control="${body.group_index}-${body.option_index}"]`)?.focus());
        }
      }
      if(p.command.action==='apply_session_review_option'){
        // This acknowledged edit changed only the plan. Carry that exact
        // revision forward, never an intervening change from another editor.
        const body=p.command.payload,row=rowById(body.set_id),local=row&&ui.drafts[identity(row)];
        if(local?.base_revision===body.base_revision&&r.data?.revision===row?.revision&&
           row?.revision===body.base_revision+1&&r.data?.set_uuid===body.set_id&&!local.review){
          local.base_revision=row.revision;rememberDraft(row,local);
        }
        if(ui.view==='advice'&&row?.adopted_from&&r.data?.set_uuid===body.set_id)
          ui.scrollTo='review-plan-adoption-'+body.set_id;
        notice={kind:'ok',text:'已保存本组计划，实际记录仍可填写。'};
      }
      if(p.command.action==='record_conditions')conditionReceipt(p.command.payload,r.data);
      if(p.command.action==='legacy')ui.legacyReturn=true;
      if(p.options.nextView&&!p.options.keepNewInput)ui.view=p.options.nextView;
      ui.lastError=null;ui.failedCommand=null;
      if(p.options.reviewForm){ui.formReview??={};ui.formReview[p.options.reviewForm]={revision:current()?.revision,closed:!activeSession(current()),name:current()?.name,notes:sessionNotes(current()),feedback:endFeedback(current()),session_rpe:current()?.session_rpe,scale:current()?.session_rpe_scale,duration:current()?.duration_seconds};}
      if(p.options.reviewConflict){ui.conflictReview??={};const row=rowById(p.options.reviewConflict);if(row)ui.conflictReview[p.options.reviewConflict]={revision:row.revision,server:{...row}};}
      if(['save_set','keep_current_set'].includes(p.command.action)){
        const id=p.command.payload.set_id;
        delete ui.conflictReview?.[id];
        delete ui.setConflicts?.[id];
        if(p.command.action==='keep_current_set'){
          const row=rowById(id),local=row&&ui.drafts[identity(row)];
          if(local&&(!p.source||p.source===local.source)){
            // The choice can discard only the exact inputs visible when clicked.
            for(const [key,value] of Object.entries(p.options.reviewed||{})){
              if(local.values[key]===value)delete local.values[key];
            }
            local.base_revision=r.data.revision;
            local.dirty=Object.keys(local.values).length>0;
            rememberDraft(row,local);
            if(!local.dirty){delete ui.drafts[identity(row)];delete ui.editing[id];}
          }
          notice={kind:'ok',text:'已保留另一处保存的记录。'};
        }
      }
    }else{
      const message=r.message||r.error||'保存失败，输入已保留。';
      ui.lastError={action:p.command.action,set_id:p.command.payload.set_id,message,conflicted:r.status==='conflicted'||r.status==='conflict'};
      if(ui.lastError.conflicted&&['save_set','keep_current_set','start_set','cancel_set_start'].includes(p.command.action)){
        const id=p.command.payload.set_id;
        ui.setConflicts??={};
        ui.setConflicts[id]={...ui.lastError,conflictId:r.data?.conflict_id};
        delete ui.conflictReview?.[id];
      }
      notice={kind:'error',text:message};ui.failedCommand=p.command.action==='apply_session_review_option'?null:p.command;ui.endRequested=false;
      if(p.command.action==='delete_session'){ui.view=ui.deleteSession?.return_view||'home';delete ui.deleteSession;ui.failedCommand=null;}
      const form=commandForm(p.command);if(form){ui.formErrors??={};ui.formErrors[form]={message,conflicted:ui.lastError.conflicted};}
    }
    if(ok&&p.formKey&&copies.get(p.formKey)?.form===commandForm(p.command)){
      try{remove(p.formKey);copies.delete(p.formKey);}
      catch(_){storageIssue();}
    }
    const key=requestKey(p.command);
    if(requests.has(key)){
      try{remove(key);requests.delete(key);}
      catch(_){storageIssue();ui.endRequested=false;return;}
    }
    pending=null;restoreNext();persist();
    if(ui.catalogQueued&&ui.view==='catalog')queueMicrotask(()=>queryCatalog());
    if(ok&&ui.endRequested&&p.command.action==='save_set')queueMicrotask(()=>flushBeforeEnd(p.command,r));
  }
  function recovery(){
    const list=[...copies.values()].filter(d=>d.form||d.db_scope!==scope||!rowById(d.set_id)||
      d.unassigned||ui.drafts[slot(d.session_uuid,d.set_id)]?.edit!==d.edit);
    const waiting=[...requests.values()].filter(p=>p.command.id!==pending?.command.id&&
      p.command.id!==ui.unverified?.id);
    if(!list.length&&!waiting.length&&!pending)return '';
    const entries=list.map(d=>{
      const here=d.session_uuid===(current()?.session_uuid||sid())&&
        (d.form?d.db_scope===scope&&Number.isInteger(d.base_revision):rowById(d.set_id));
      const label=d.unassigned?'旧版组号有歧义，仅供核对':d.db_scope!==scope?'上次启用':
        d.form?'待确认表单':here?'其他来源':'其他场次或已删除组';
      return `<p>${label} · 场次 ${esc(d.session_uuid)} · ${d.form?esc(forms[d.form]):'组 '+esc(d.set_id)} · 来源 ${esc(d.source)} · 版本 ${esc(d.base_revision)}</p>
        <pre>${esc(JSON.stringify(d.values))}</pre>
        ${here&&!pending?button('recover-draft','取回这份输入，核对后再保存','secondary',`data-id="${esc(d.edit)}"`):''}`;
    });
    const commands=[...(pending?[pending]:[]),...waiting].map(p=>
      `<p>${p.command.db_scope===scope?'待确认':'上次启用，未重发'} · ${esc(p.command.id)}</p><pre>${esc(JSON.stringify(p.command))}</pre>`);
    return `<details class="form-panel" data-testid="local-recovery">
      <summary>核对本地记录${list.length?' · '+list.length+' 份其他输入':''}${commands.length?' · '+commands.length+' 个请求':''}</summary>
      <p class="helper">清除浏览器数据会丢失未交付的输入和重试编号。请先核对回执。</p>
      ${commands.join('')}${entries.join('')}</details>`;
  }
  function banners(){
    let html=`<div role="alert" data-storage-error ${storageError?'':'hidden'}>${esc(storageError)}</div>`;
    if(pending?.command.action){const stale=pending.message||Date.now()-pending.started>10000;html+=`<div class="notice pending" role="status">${I('clock')}<span>${stale?esc(pending.message||'还未收到回执，输入保留在本机。可使用同一请求重试。'):pending.command.action==='catalog'?'正在搜索动作…':pending.command.action==='add_exercises'?'正在添加动作，成功后返回训练…':pending.command.action==='session_review'?'正在准备回顾…':'正在保存本次操作；其他组可继续填写…'}</span>${stale?button('retry','重试','quiet'):''}</div>`;}
    if(notice)html+=`<div class="notice ${notice.kind==='error'?'error':''}" role="${notice.kind==='error'?'alert':'status'}"><span>${esc(notice.text)}</span>${button('dismiss',I('close'),'icon','aria-label="关闭提示"')}</div>`;
    if(ui.unverified)html+=`<details class="notice"><summary>上次启用时有操作未确认，未自动重发。请先核对原组。</summary><pre>${esc(JSON.stringify(ui.unverified,null,2))}</pre></details>`;
    if(!pending||pending.message)html+=recovery();
    if(ui.failedCommand&&!ui.lastError?.conflicted)html+=`<div class="notice">${button('retry-failed','重试这项操作','secondary')}</div>`;
    if(ui.undo)html+=`<div class="notice"><span>记录已删除。</span>${button('undo',`${I('undo')}撤销删除`,'quiet')}</div>`;
    return html;
  }
  function home(){
    const active=snap.active_sessions||[], month=snap.month||snap.today?.slice(0,7)||new Date().toISOString().slice(0,7);
    const selected=snap.selected_date||snap.today||`${month}-01`,sessions=Array.isArray(snap.calendar)?snap.calendar:(snap.calendar?.sessions||[]);
    const parts=month.split('-').map(Number), total=new Date(parts[0],parts[1],0).getDate(),offset=(new Date(parts[0],parts[1]-1,1).getDay()+6)%7;
    const daily={};sessions.forEach(s=>{const d=s.date||s.local_date||s.session_date;if(d)(daily[d]??=[]).push(s);});
    const chosen=daily[selected]||[];
    const hero=active.length?`<div class="hero"><div class="eyebrow">当前训练</div><h2>继续本次训练</h2><p>${esc(active.length===1?active[0].name||'自由训练':`${active.length} 场训练尚未结束，选择要继续的一场。`)}</p>${active.length===1?button('open-session',`${I('play')}继续训练`,'primary',`data-id="${esc(active[0].id)}" data-testid="continue-training"`):active.map(s=>button('open-session',`${esc(s.name||'自由训练')} · ${date(s.started_at)}`,'secondary full tight',`data-id="${esc(s.id)}"`)).join('')}${button('open-start','另开一场','quiet tight')}</div>`:`<div class="hero" data-testid="training-empty-state"><h2>开始训练</h2><p>添加动作，逐组记录重量、次数与 RIR。</p>${button('open-start',`${I('plus')}开始训练`,'primary full','data-testid="start-training"')}</div>`;
    let days='';for(let n=0;n<offset;n++)days+='<div></div>';for(let d=1;d<=total;d++){const key=`${month}-${String(d).padStart(2,'0')}`,rows=daily[key]||[],completed=rows.reduce((n,s)=>n+(s.completed_sets||0),0),open=rows.some(s=>s.disputed_sets);days+=`<button class="day ${key===snap.today?'today':''} ${key===selected?'selected':''}" data-action="select-date" data-date="${key}" aria-label="${key}${rows.length?`，${rows.length}场训练，${completed}组完成${open?'，另有待核组':''}`: '，暂无记录'}" aria-pressed="${key===selected}"><span>${d}</span>${rows.length?`<span class="count">${open?'待核':rows.length>1?`${rows.length}场`:`${completed}组`}</span><i class="dot"></i>`:'<span class="count">&nbsp;</span>'}</button>`;}
    return {top:`<div class="title"><div class="eyebrow">训练工作区</div><h1>力量训练</h1></div>${button('health-overview','健康总览','quiet','aria-label="返回健康总览"')}${button('management',I('settings'),'icon','aria-label="训练管理"')}`,body:`${hero}<div class="calendar" data-testid="training-calendar"><div class="calendar-heading">${button('prev-month',I('back'),'icon','aria-label="上个月"')}<h2>${parts[0]} 年 ${parts[1]} 月</h2>${button('next-month',I('next'),'icon','aria-label="下个月"')}</div><div class="calendar-grid">${['一','二','三','四','五','六','日'].map(x=>`<div class="weekday">${x}</div>`).join('')}${days}</div><div class="calendar-note"><span><i class="outline-legend"></i>今天</span><span><i class="dot-legend"></i>有训练记录</span>${button('today','回到今天','quiet')}</div></div><div class="section-heading"><h3>${esc(selected)} 的训练</h3><small>${chosen.length?`${chosen.length} 场`:'暂无记录'}</small></div><div class="stack">${chosen.map(sessionCard).join('')||'<div class="empty"><p>这一天暂无训练记录。</p><small>未记录不代表没有训练。</small></div>'}</div>${button('open-plan','使用已有计划','quiet spaced')}`,testid:'strength-home'};
  }
  function sessionCard(s){return `<article class="session-card" data-testid="session-card-${esc(s.id)}"><button class="session-card-open" data-action="open-session" data-id="${esc(s.id)}" aria-label="查看训练：${esc(s.name||'自由训练')}"><div class="row between"><h3>${esc(s.name||'自由训练')}</h3><span class="badge ${activeSession(s)?'green':''}">${stateNames[s.session_status]||'状态未知'}</span></div><p>${esc((s.exercise_names||[]).slice(0,3).join(' · ')||'尚未添加动作')}</p><div class="session-meta"><span>${s.started_at?date(s.started_at,true):'发生时间未知'}</span><span>${s.completed_sets||0} 组完成${s.disputed_sets?` · ${s.disputed_sets} 组待核`:''} · ${s.exercise_count||0} 个动作</span></div></button><div class="session-card-actions">${button('home-delete-session',`${I('trash')}删除训练`,'danger',`data-id="${esc(s.id)}" aria-label="删除训练：${esc(s.name||'自由训练')}" ${pending?'disabled':''}`)}</div></article>`;}
  function start(){const t=ui.start;return {top:`${back('home')}<div class="title"><h1>开始今天的训练</h1><div class="caption">${esc(snap.today||'')} · 使用真实当前时间</div></div>`,body:`<div class="stack"><button class="choice-card ${!t.template_id?'selected':''}" data-action="choose-free"><div class="row between"><h3>自由训练</h3>${!t.template_id?I('check'):I('dumbbell')}</div><p>先选动作，直接记录。无需模板或参考组。</p></button><div class="form-panel stack"><div><div class="subtle-title">今天准备练（可选）</div><div class="chips">${(snap.regions||[]).map(r=>button('start-region',r.name,'chip '+(t.region===r.id?'active':''),`data-id="${esc(r.id)}" aria-pressed="${t.region===r.id}"`)).join('')}</div></div></div><details class="form-panel" ${t.template_id?'open':''}><summary>使用已有计划</summary><label class="spaced">选择已保存的计划<select data-local="start.template_id" aria-label="已有计划"><option value="">不使用计划</option>${(snap.templates||[]).map(tpl=>`<option value="${esc(tpl.id)}" ${t.template_id===tpl.id?'selected':''}>${esc(tpl.name)}</option>`).join('')}</select></label>${!(snap.templates||[]).length?'<p class="helper">还没有模板，可以直接自由训练。</p>':''}</details><p class="helper">浏览历史日期不会改变这场新训练的开始时间。</p></div>`,footer:button('start-session',`${I('play')}${t.template_id?'开始计划训练':'开始自由训练'}`,'primary full',`data-testid="start-free-training" ${pending?'disabled':''}`)};}

  // Plain text only. Keep the recorded setting distinct from a mass;
  // this label never supplies a missing unit or changes the stored value.
  function loadReading(value,unit) {
    if(unit==='level'||unit==='stack_level')return (unit==='stack_level'?'配重':'')+'第 '+value+' 档';
    return value+' '+(unit||'单位未知');
  }
  function targetQuantity(target) {
    const {reps_min:min,reps_max:max}=target;
    if(min!=null&&max!=null)return `${min}${min===max?'':'–'+max} 次`;
    if(min!=null)return `至少 ${min} 次`;
    if(max!=null)return `至多 ${max} 次`;
    return target.duration_s!=null?`${target.duration_s} 秒`:target.distance_m!=null?`${target.distance_m} 米`:'';
  }
  function targetText(target={}) {
    const measure=targetQuantity(target);
    const load=target.load_value!=null?loadReading(target.load_value,target.load_unit):'';
    return [load,measure].filter(Boolean).join(' × ') +
      (target.rir!=null?`${load||measure?' · ':''}RIR ${target.rir}`:'');
  }
  function planReading(plan) {
    const roles={};
    const entries=(plan||[]).map((row,index)=>{
      const target=row.target||row.planned||{},role=target.set_type||row.set_type||'work';
      roles[role]=(roles[role]||0)+1;
      return {label:targetText(target),role,ordinal:roles[role],number:row.set_number??index+1};
    }).filter(row=>row.label);
    if(!entries.length)return '<p class="helper">未填写组目标，可直接录入实际。</p>';
    if(Object.keys(roles).length>1||!roles.work)return entries.map(row=>
      `<p>${esc(setTypes[row.role]||'类型待确认')} ${row.ordinal} · ${esc(row.label)}</p>`).join('');
    if(entries.length===plan.length&&entries.every(row=>row.label===entries[0].label))
      return `<p>${esc(entries[0].label)} × ${entries.length} 组</p>`;
    return entries.map(row=>`<p>第 ${esc(row.number)} 组 · ${esc(row.label)}</p>`).join('');
  }
  function reviewOptions(action) {
    const view=reviewState(),review=view.review,check=action?.local_applicability,inst=instance(action?.instance_id);
    if(view.status!=='ready'||review?.reading_permission!=='permitted'||!activeSession(current())||
       review.session_uuid!==current().session_uuid||review.plan_revision!==view.plan_revision||
       action?.condition?.side!==inst?.condition?.side||
       action?.condition?.equipment_instance_id!==inst?.condition?.equipment_instance_id||
       !inst||check?.candidate_permitted!==true||check.instance_id!==inst.id)return [];
    return (action.option_selectors||[]).flatMap(selector=>{
      const {group_index:groupIndex,option_index:optionIndex,target_set_uuid:id}=selector;
      const row=rowById(id),group=action.groups?.[groupIndex],option=group?.options?.[optionIndex];
      if(!row||!recordable(inst,row)||selector.instance_id!==inst.id||row.session_exercise_id!==inst.id||
         group?.set_uuid!==id||group.original_target?.set_uuid!==id||row.revision!==group.original_target.revision||
         !option||option.basis?.target_set_uuid!==id||row.started_at||row.completion_state!=='draft'||
         row.set_type!=='work'||roleOf(row)!=='work'||
         roleNumber(inst,row)!==option.confirmation?.target_position)return [];
      return [{group,groupIndex,option,optionIndex,row,selector}];
    });
  }
  function matchingPlan(action,row) {
    return (action?.groups||[]).some(group=>group.set_uuid===row?.set_uuid&&
      group.original_target?.revision===row.revision&&group.options?.some(o=>o.confirmation?.status==='already_planned'));
  }
  function optionShortcut(target) {
    if(!target||ui.view==='advice'||reviewState().status!=='ready')return '';
    const {inst,row}=target,action=reviewAction(inst.id),options=reviewOptions(action);
    // A later group's option is labelled by its own real source. Opening it
    // cannot reorder the first set, remove a warm-up or prefill a draft.
    const choice=options.find(c=>c.row===row)||options[0];
    if(!choice)return matchingPlan(action,row)?
      `<p class="target-in-plan" data-testid="in-plan">${esc(setLabel(inst,row))} · 方案已在计划中，无需重复采纳。</p>`:'';
    const {option,row:dest}=choice,access=option.confirmation,source=option.basis.source_observation;
    const evidence=row===dest?'':`上次 ${source.reps} 次${access.reached_upper?'达到上限':''}，`;
    const label=evidence+(access.status==='check_plan'?'核对本组调整':
      row!==dest&&roleOf(row)==='work'?'查看这组方案':'本组有可选进阶');
    return button('view-review-options',esc(itemTitle(inst)+setLabel(inst,dest)+' · '+label),
      'secondary',`data-id="${esc(inst.id)}" data-set-id="${esc(dest.set_uuid)}"`);
  }
  function historyLabel(history) {
    if(history.status==='no_history'||history.status==='first_record')return '首次记录';
    if(history.status==='history_not_comparable'&&(history.reason_codes||[]).some(v=>v.startsWith('daily_missing_')))
      return '历史实记，条件待核对';
    if(['history_not_comparable','conditions_differ','different_conditions'].includes(history.status))return '有历史，条件不同';
    if(history.latest_session&&(history.records||[]).length)
      return history.last_work_actuals?.some(row=>!history.records.some(r=>r.set_uuid===row.set_uuid))?
        '最近可比场次的实记':'上次实际完成';
    return '暂无可核对的历史参考';
  }
  function goalReading(goals,labels) {
    if(!goals)return '';
    const names=(goals.muscle_target_ids||[]).map(id=>labels?.muscles?.[id]||id);
    const possible=(goals.possible_muscle_target_ids||[]).map(id=>labels?.muscles?.[id]||id);
    const outcomes=(goals.outcome_options||[]).map(row=>labels?.outcomes?.[row.domain_id]||row.domain_id);
    const selected=goals.outcome_selection,scopes={session:'场次',template:'模板',exercise:'动作',profile:'个人目标'};
    return `<div class="review-evidence">
      ${names.length?`<p>目标肌群 · ${esc(names.join('、'))}（${esc(scopes[goals.muscle_scope]||'')}）</p>`:''}
      ${possible.length?`<p>动作的肌群目标待分配 · ${esc(possible.join('、'))}</p>`:''}
      ${goals.outcome_status==='selected'?`<p>训练目标 · ${esc(labels?.outcomes?.[selected.domain_id]||selected.domain_id)}
        （${esc(scopes[goals.outcome_scope]||'')} · ${date(selected.effective_from)}生效${selected.effective_to?'至 '+date(selected.effective_to):''}）</p>`:
        `<p>${goals.outcome_status==='ambiguous'?'待分配训练目标':goals.outcome_status==='expired'?'训练目标超出有效期':'训练目标未指定'}${outcomes.length?' · '+esc(outcomes.join('、')):''}</p>`}
    </div>`;
  }
  function muscleCoverageReading(coverage,labels) {
    const counts=coverage?.coverage||{},total=counts.eligible_completed_work_parent_sets;
    if(total==null)return '';
    return `<details class="tight"><summary>已审核解剖暴露</summary><div class="review-evidence">
      <p>有已审核映射 ${esc(counts.approved_mapped_parent_sets)} / ${esc(total)} 个合格工作父组（全局覆盖）</p>
      <p>尚未映射 ${esc(counts.unmapped_parent_sets)} 组 · 条件缺失 ${esc(counts.condition_unresolved_parent_sets)} 组 · 条件不符 ${esc(counts.condition_mismatch_parent_sets??0)} 组</p>
      ${(coverage.targets||[]).map(row=>{const counts=row.target_role_counts||{},intervals=row.inter_direct_exposure_intervals||[];
        const covered=row.direct_count==null?'':` · 已量化 ${esc(row.direct_count+row.indirect_count)}/${esc(total)} 组`;
        return `<div id="review-anatomical-${esc(row.target_id)}" data-testid="review-anatomical-target"><p><strong>${esc(labels?.muscles?.[row.target_id]||row.target_id)}</strong> · 直接 ${esc(row.direct_count??'未知')}
          · 间接 ${esc(row.indirect_count??'未知')}${covered}${row.target_reviewed_parent_sets?
            ` · 已标记未知 ${esc(counts.unknown??0)} · 仅作背景 ${esc(counts.context_only??0)}`:''}
          ${counts.condition_pending?` · 条件待核对 ${esc(counts.condition_pending)}`:''}</p>
          <p class="helper">${row.last_direct_exposure_at?
            `最近直接训练 ${date(row.last_direct_exposure_at,true)} · ${esc(row.distinct_direct_sessions)} 场`:
            '当前范围没有可核对的直接训练。'}
            ${intervals.length?` · 最近场间间隔 ${esc(Math.round(intervals.at(-1).interval_seconds/360)/10)} 小时`:
            row.distinct_direct_sessions===1?' · 只有一场直接训练，无法计算间隔。':''}</p>
          ${intervals.length>1?`<details><summary>全部直接训练场间间隔</summary><p class="helper">${esc(intervals.map(item=>Math.round(item.interval_seconds/360)/10).join('、'))} 小时</p></details>`:''}
        </div>`;
      }).join('')}
    </div></details>`;
  }
  const comparisonDirections={higher:'同条件观察值上升',lower:'同条件观察值下降',stable:'同条件观察值持平',
    mixed:'同条件观察值有升有降',insufficient:'可比较的场次不足'};
  function reviewTracks(tracks, scope) {
    const endpoint={repetitions:['次数','reps'],duration:['时长','duration_s'],distance:['距离','distance_m']};
    const reasons={review_physical_condition_incompatible:'器械或实际条件与本次不同',
      review_training_protocol_incompatible:'训练协议未完整记录或与本次不同',
      review_original_group_not_unique:'同一场次原组位未能唯一对齐',
      distinct_training_days_insufficient:'不同日期的同条件观察不足',
      outcome_series_condition_or_protocol_unknown:'实际条件或协议未确认',
      outcome_series_quality_restricted_or_unknown:'动作质量受限或未确认',
      outcome_series_observation_restricted:'疼痛或动作技术限制',
      outcome_series_load_unknown:'实际负荷口径不足',
      outcome_series_measurement_missing:'没有可用的实际读数'};
    return (tracks||[]).map(track=>{
      const [label,field]=endpoint[track.measurement_mode||'repetitions']||['实际记录','value'];
      const measured=track.observed_session_count==null?`${track.comparable_session_count} 场`:
        `${track.observed_session_count} 场实际 · ${track.comparable_session_count} 场符合比较条件`;
      return `<details class="tight" id="review-track-${esc(scope)}-${esc(track.series_id)}" data-testid="review-comparison-track"><summary>${esc((comparisonDirections[track.direction]||comparisonDirections.insufficient).replace('观察值',label))}
      · 原第 ${esc(track.position)} 组 · ${esc(measured)}</summary>
      <p class="helper">${esc(track.title)}</p>
      ${track.equipment_instance_id?`<p class="helper evidence-refs">原器械 · ${esc(track.equipment_instance_id)}</p>`:''}
      <p class="helper">${esc(Object.values(track.training_protocol||{}).filter(Boolean).join(' · '))}</p>
      ${track.points.map(point=>`<p>${date(point.occurred_at,true)} · ${observation({rir:point.rir,rir_interval:point.rir_interval,
        rpe:point.rpe,rpe_scale:point.rpe_scale,[field]:point[field],load_value:point.recorded_load,load_unit:point.recorded_unit})}
        ${point.exercise_position!=null?' · 动作位置 '+esc(point.exercise_position+1):''}</p>
        <p class="helper evidence-refs">原组 ${esc(point.record_refs.join('、'))}${point.revision!=null?' · 原组修订 '+esc(point.revision):''}</p>`).join('')}
      ${track.comparison_limitations?.length?`<p class="helper">${esc(track.comparison_limitations.map(reason=>reasons[reason]||reason).join('、'))}</p>`:''}
      ${track.limitations?.includes('rir_missing_effort_unknown')?`<p class="helper">如未记录 RIR，无法核对各场的努力程度。</p>`:''}
      </details>`;
    }).join('');
  }
  function targetPerformanceReading(performance,labels) {
    if(!performance)return '';
    const status={single_exercise_only:'仅有一个可比动作，肌群层面的证据有限',
      mixed:'不同动作的观察方向分化',concordant:'可比较动作的观察方向一致',
      within_exercise_mixed:'部分动作内部的观察方向分化，跨动作方向未确定',insufficient:'按目标比较的证据不足'};
    const scope={exercise:'该动作明确指定',session:'沿用本场单一目标',template:'沿用模板单一目标'};
    return (performance.targets||[]).map(row=>{
      const legacy=row.historical_exercise_count==null;
      const description=legacy?{mixed:'已记录的动作方向分化',concordant:'已记录的动作方向一致'}[row.status]||status[row.status]:status[row.status];
      const coverage=legacy?`${esc(row.comparable_exercise_count)} 个可比动作`:
        `${esc(row.declared_exercise_count)} 个计划动作 · ${esc(row.historical_exercise_count)} 个有历史 · ${esc(row.comparable_exercise_count)} 个能比较方向`;
      return `<div class="review-evidence" id="review-target-${esc(row.target_id)}" data-testid="review-target-performance">
      ${row.headline?`<h3>${esc(row.headline)}</h3>`:''}
      <p><strong>${esc(labels?.muscles?.[row.target_id]||row.target_id)}</strong> · ${esc(description)} · ${coverage}</p>
      ${row.brief?`<p>${esc(row.brief)}</p>`:''}
      <details class="tight"><summary>核对训练目标和动作轨迹</summary>
      ${row.exercises.map(action=>`<p><strong>${esc(action.exercise_name)}</strong> · ${esc(action.declared_scopes.map(source=>scope[source]).filter(Boolean).join('、'))}
        · ${esc(!legacy&&action.direction==='mixed'?'动作内的观察方向分化':comparisonDirections[action.direction])}</p>${reviewTracks(action.tracks,`${row.target_id}-${action.exercise_id}`)}`).join('')}
      </details></div>`;
    }).join('')+(performance.unassigned_actions||[]).map(action=>`<p class="helper" id="review-unassigned-${esc(action.instance_id)}" data-testid="review-unassigned-target">
      ${esc(action.exercise_name)} · ${action.status==='ambiguous'?'候选目标有多个，动作目标待分配':'动作目标未指定'}
      ${action.possible_target_ids?.length?' · '+esc(action.possible_target_ids.map(id=>labels?.muscles?.[id]||id).join('、')):''}</p>`).join('');
  }
  function reviewSleepPair(group,row) {
    const recorded=observation({reps:row.reps,rir:row.rir,load_value:row.recorded_load,load_unit:row.recorded_unit});
    const sleepMinutes=row.sleep_minutes==null?'时长未知':esc(row.sleep_minutes)+' 分钟';
    const originals=row.record_refs||[], sourceRevisions=row.sleep_source_revisions||[];
    return `<details class="tight" data-testid="review-sleep-pair" data-record-ref="${esc(originals[0])}">
      <summary>${date(row.training_started_at||row.date)}训练 · ${recorded} · 此前主睡眠 ${sleepMinutes}</summary>
      <div class="helper" data-testid="review-sleep-pair-original">
        <p>${date(row.training_started_at||row.date,true)}训练${group.position!=null?' · 原第 '+esc(group.position)+' 组':''} · ${recorded}</p>
        ${group.equipment_instance_id?`<p class="evidence-refs">原器械 · ${esc(group.equipment_instance_id)}</p>`:''}
        <p class="evidence-refs">原组 ${esc(originals.join('、'))}${row.revision!=null?' · 原组修订 '+esc(row.revision):''}</p>
      </div>
      <div class="helper" data-testid="review-sleep-pair-source">
        <p>此前主睡眠 ${sleepMinutes} · ${date(row.sleep_start,true)} 至 ${date(row.sleep_end,true)}</p>
        ${Array.isArray(row.sleep_protocol)?`<p>睡眠来源与设备 · ${esc(row.sleep_protocol.filter(Boolean).join(' · '))}</p>`:''}
        ${sourceRevisions.length?sourceRevisions.map(source=>`<p class="evidence-refs" data-sleep-source-id="${esc(source.record_ref)}">
          睡眠原记录 ${esc(source.record_ref)}${source.revision_sha256?' · 来源修订 '+esc(source.revision_sha256):''}</p>`).join(''):
          `<p class="evidence-refs">睡眠原记录 ${esc((row.sleep_source_record_ids||[]).join('、'))}</p>`}
      </div>
    </details>`;
  }
  function reviewClues(action) {
    const names={exercise_position:'动作位置',prior_completed_work_sets:'前置工作组',rir:'RIR',rest_seconds:'休息时长'};
    const refs=values=>values?.length?`<p class="helper evidence-refs">原记录 · ${esc(values.join('、'))}</p>`:'';
    function contrasts(groups,label){return (groups||[]).map(item=>`<p><strong>${label}</strong> · ${date(item.date)}</p>
      ${(item.observations||[]).map(row=>`<p class="helper">对照 ${date(row.previous_date)} · 次数变化 ${row.reps_change>0?'+':''}${esc(row.reps_change)}
        · 位置 ${esc(row.exercise_order_before??'未知')} → ${esc(row.exercise_order_now??'未知')}
        · 前置工作组 ${esc(row.prior_work_sets_before??'未知')} → ${esc(row.prior_work_sets_now??'未知')}</p>
        ${refs([...(row.previous||[]),...(row.current||[])])}`).join('')}`).join('');}
    return (action?.clues||[]).map(clue=>`<details class="review-evidence tight">
      <summary>${clue.kind==='prior_work_order'?'动作顺序与前置工作组':'前置主睡眠与历史训练'}</summary>
      <p>${esc(clue.summary)}</p>
      ${clue.kind==='prior_work_order'?`
        <p class="helper">覆盖 ${esc(clue.distinct_comparison_sessions)} / ${esc(clue.observed_session_count)} 场可核对训练</p>
        <p class="helper">缺失条件 · ${esc(Object.entries(clue.missing_condition_sessions||{}).map(([key,n])=>`${names[key]} ${n} 场`).join('、'))}</p>
        ${contrasts(clue.support,'同向观察')}${contrasts(clue.counterexamples,'反例')}${contrasts(clue.mixed_observations,'同场结果不一致')}`:
        (clue.series||[]).map(group=>(group.observations||[]).map(row=>reviewSleepPair(group,row)).join('')).join('')}
      ${(clue.limitations||[]).map(line=>`<p class="helper">${esc(line)}</p>`).join('')}
    </details>`).join('');
  }
  function restrictedHistory(history,inst) {
    const rows=history?.restriction_records||[];
    if(!rows.length)return '';
    const originals=(list,label)=>list.map(row=>{
      const stamp=row.ended_at||row.started_at;
      const role=row.work_position?'第 '+row.work_position+' 个工作组':setTypes[row.set_type]||'组类型待确认';
      const stopped=['aborted','failed'].includes(row.completion_state);
      const details=[stopped?'中止':row.completion_state==='completed'?'已完成':row.completion_state==='skipped'?'已跳过':'',
        row.conflicted?'修订冲突待核对':'',
        row.stop_reason&&row.stop_reason!=='unknown'?stopReasons[row.stop_reason]||row.stop_reason:
          stopped?'中止原因未记录':'',
        row.stop_reason==='pain'?'':row.pain_flag?'有不适':row.pain_flag==null?'不适情况未记录':'',
        row.quality_status==='technique_limited'&&row.stop_reason!=='technical_limit'?'动作质量受限':'',
        row.quality_note].filter(Boolean);
      const source={manual:'手动记录',offline:'离线记录',import:'导入记录'}[row.source_method]||
        row.source_method||'来源未记录';
      const equipment=row.condition?.equipment_instance_id;
      const tool=equipment&&equipment===inst?.condition?.equipment_instance_id?inst.equipment_instance_label:null;
      const origin=row.source_position!=null?'第 '+(row.source_position+1)+' 项 · ':'';
      return `<p data-source-instance="${esc(row.session_exercise_id)}"
        data-history-set-id="${esc(row.set_uuid)}" data-revision="${esc(row.revision)}">
        ${label} · ${esc(origin)} ${stamp?date(stamp,true):'时间待核对'} · ${esc(role)}<br>
        ${observation(row)}${details.length?' · '+esc(details.join('、')):''}<br>
        <small>${esc(source)} · ${esc(planScope(row.condition?.side,tool))}<br>
        原组 ${esc(row.set_number??'—')} · 修订 ${esc(row.revision)}</small></p>`;
    }).join('');
    return `<details class="tight" data-testid="restricted-originals"><summary>核对受限原组和最近可比完成</summary>
      ${originals(rows,'待核对')}${originals(history.latest_work_completions||[],rows.some(r=>r.other_instance)?'本项最近可比完成':'最近可比完成')}</details>`;
  }
  function reviewCard(inst,rows,basis) {
    const view=reviewState(),action=reviewAction(inst.id);
    const history=action?.history||{},latest=history.latest_session;
    const planned=(action?.original_plan||rows).map(row=>({...row,target:row.target||row.planned}));
    const equipment=action?.condition?.equipment_instance_id;
    const assigned=Boolean(action?.goals?.muscle_target_ids?.length);
    const available=reviewOptions(action).length;
    const planTitle=reviewStatus(view).locked?'开练时计划':rows.some(r=>r.adopted_from)||view.status==='stale'?'当前计划':'本次原计划';
    return `${view.status==='ready'&&action?.state_reading&&view.review.today_reading?.instance_id!==inst.id?`<p class="action-check">${esc(action.state_reading)}</p>`:''}
      ${actionReading(action)}
      ${restrictedHistory(history,inst)}
      <div class="review-columns" data-testid="review-action-${esc(inst.id)}" data-equipment-instance-id="${esc(equipment)}">
      <section data-testid="original-plan-${esc(inst.id)}" id="review-plan-${esc(inst.id)}" tabindex="-1"><h3>${planTitle}</h3>${planReading(planned)}<small>${esc(basis)}</small>
        ${equipment?`<p class="helper evidence-refs">计划位置 ${esc(action.position+1)} · 器械 ${esc(equipment)}</p>`:''}</section>
      <section data-testid="previous-actual-${esc(inst.id)}"><h3>${inst.free_recording?.sources[0]?.missing.length?'有实记，条件待确认':action?historyLabel(history):'上次实际完成'}</h3>
        ${latest?`<p class="helper">${date(latest.occurred_at||latest.started_at)} · ${(history.records||[]).length} 个实际组</p>
          ${(history.records||[]).map((row,index)=>{const r=row.observation||row;return `<p>第 ${esc(r.set_number??index+1)} 组 · ${observation(r)}</p>`;}).join('')}
          ${button('review-history','查看历史组','quiet',`data-id="${esc(inst.id)}"`)}`:
          `<p class="helper">${action?(historyLabel(history)==='首次记录'?'暂无该动作的个人训练记录。':'可打开动作历史查看原记录。'):
            ['running','slow'].includes(view.job?.status)?'正在核对可比记录，可先填写实际。':'可打开动作历史查看原记录。'}</p>`}
      </section>
    </div>
      ${action?.recent_reading?`<div class="review-links">
        ${recentLink(action)}
        ${activeSession(current())?button('advice',available?`可选建议 · ${available} 项`:'查看本组依据',
          available?'primary':'quiet',`data-id="${esc(inst.id)}"`):''}</div>`:''}
      ${action?.comparison_trajectories?.length?
      `<details class="review-evidence tight" data-testid="${assigned?'review-action-tracks':'review-unassigned-action-tracks'}">
        <summary>核对这个动作的实际轨迹</summary>
        ${reviewTracks(action.comparison_trajectories,`${assigned?'action':'unassigned'}-${inst.id}`)}
      </details>`:''}${reviewClues(action)}`;
  }
  function trainingState(actions) {
    const byMessage=new Map();
    for(const action of actions||[]) {
      if(!action.state_reading)continue;
      const names=byMessage.get(action.state_reading)||new Set();
      names.add(action.exercise_name);
      byMessage.set(action.state_reading,names);
    }
    return Array.from(byMessage,([message,names])=>
      `<p data-testid="review-today"><strong>${esc(byMessage.size>1?[...names].join('、'):'本场状态')}</strong> · ${esc(message)}</p>`).join('');
  }
  function noCandidateReading(actions,fallback='目前没有获许可的调整。') {
    if(actions.some(a=>a.local_applicability?.candidate_permitted===false||
        ['restricted','fatigue'].includes(a.local_applicability?.status)))
      return '先处理已记录的限制，仍可自行记录实际情况。';
    const held=status=>actions.some(a=>a.groups?.some(g=>g.options?.some(o=>o.confirmation?.status===status)));
    const block=actions.flatMap(a=>a.groups||[]).flatMap(g=>g.options||[])
      .find(o=>o.confirmation?.status==='equipment_unavailable')?.confirmation;
    if(block)return block.reason+'。只保留试算，不改计划。';
    if(actions.some(a=>a.reason_codes?.includes('confirmed_equipment_steps_required')))
      return '请先核对本场器械的可用档位和单位，仍可按实际情况记录。';
    if(held('already_planned'))return '方案已在计划中，无需重复采纳。';
    if(held('conditions_unconfirmed'))return '原组归属或执行条件待核对，先查看本组依据。';
    if(held('other_group'))return '其他组实绩只作参考，不能据此改写本组计划。';
    if(!actions.some(a=>a.original_plan?.some(row=>Object.keys(row.target||{}).length)))
      return fallback+'尚未选定本场工作组目标，可按实际情况记录。';
    return fallback+'可继续记录实际情况，历史实绩不作为今天的目标。';
  }
  function observationReading(rows, prefix) {
    return (rows||[]).map(row=>{
      const label=({month:'月报',week:'周报',pretraining:'上次练前回顾'})[row.prior_kind];
      return `<div id="${esc(prefix+row.id)}" data-testid="review-observation">
        <p>${label?`<strong>${label}跟进</strong> · `:''}${esc(row.reading)}</p>
        ${row.plan_status!=='selected'?`<p>${esc(row.plan_reading)}</p>`:''}
        <details class="tight"><summary>核对${esc(row.exercise)}原组</summary>
        ${row.records.map(record=>`<p class="helper evidence-refs" data-review-original="${esc(record.id)}">
          ${record.occurred_at?date(record.occurred_at,true):esc(record.date)} · ${esc(record.value??'未记录')} ${esc(({repetitions:'次',m:'米',s:'秒'})[record.unit]||record.unit||'')}
          · 原组 ${esc(record.id)} · 修订 ${esc(record.revision)}</p>`).join('')}
        </details>
      </div>`;
    }).join('');
  }
  function muscleJudgmentReading(entries, historical=false, observationsShown=false, explanation=false) {
    if(!entries?.length)return '';
    const firstLegacy=entries.find(row=>row.status==='completed'&&!row.next_step?.reason);
    return `<section class="review-evidence" data-testid="muscle-judgment"><h3>部位表现研判</h3>
      ${entries.map(row=>{
        const step=row.next_step, candidate=row.candidate, original=row.personal_refs||{};
        const detailId=(kind,ref)=>`muscle-judgment-${kind}-${historical?'old-':''}${row.target_id}-${ref}`;
        const label=historical?'原签发行动':explanation?'附加说明（只读）':entries.length>1&&step?.reason?'该部位优先行动':'本场优先行动';
        const evidence=[...new Set([...(step?.reason_records||[]),...(step?.alternative_records||[]),
          ...(step?.baseline_record_ref?[step.baseline_record_ref]:[])])];
        const recommendation=step&&(step.reason||row===firstLegacy)?`<div data-testid="muscle-judgment-priority">
          <p><strong>${label}</strong> · ${esc(step.exercise)} · ${esc(step.condition)}</p>
          ${step.reason?`<p>${esc(step.reason)}</p>`:''}${step.alternative?`<p class="helper">${esc(step.alternative)}</p>`:''}
          <p class="helper">记录${esc(step.record)}。支持 · ${esc(step.would_support)}。削弱 · ${esc(step.would_weaken)}。</p>
          ${evidence.length?`<details class="tight"><summary>定位行动原组</summary>${evidence.map(ref=>
            button('judgment-detail',`${esc(original[ref]?.date||'')} ${esc(original[ref]?.exercise||'')} 原组`,
              'quiet',`data-id="${esc(detailId('original',ref))}"`)).join('')}</details>`:''}
          ${[...new Set([...(step.reason_sources||[]),...(step.alternative_sources||[])])].map(ref=>button('judgment-detail','核对观察方法','quiet',`data-id="${esc(detailId('source',ref))}"`)).join('')}
          ${candidate&&!historical?button('advice','查看原流程的可选安排','quiet',`data-id="${esc(candidate.instance_id)}"`):''}
        </div>`:'';
        const statements=(row.statements||[]).map(([label,item])=>`<p>${esc(label)} · ${esc(item.text)}</p>
          <p class="helper">${esc((item.records||[]).map(ref=>original[ref]?.exercise||original[ref]?.metric).filter(Boolean).join('、'))}</p>`).join('');
        const records=Object.entries(original).map(([ref,point])=>{
          const reading=point.record_kind==='body'?`${esc(point.value)} ${esc(point.unit)}`:
            observation({reps:point.reps,duration_s:point.duration_s,distance_m:point.distance_m,load_value:point.load,
              load_unit:point.load_unit,rir:point.rir,rir_interval:point.rir_interval,rpe:point.rpe});
          const identity=point.id||(point.record_refs||[]).join('、');
          return `<details id="${esc(detailId('original',ref))}" class="tight" data-testid="muscle-judgment-original" data-record-ref="${esc(identity)}">
            <summary>${esc(point.date||'')} · ${esc(point.exercise||point.metric||'记录')} · ${reading}</summary>
            <p class="helper evidence-refs">原记录 ${esc(identity)}${point.revision!=null?' · 修订 '+esc(point.revision):''}</p>
          </details>`;
        }).join('');
        const sources=(row.methods||[]).map(method=>{
          const source=row.sources?.[method.source]||{};
          return `<details id="${esc(detailId('source',method.source))}" class="tight" data-testid="muscle-judgment-source"><summary>${esc(source.title||'已定位方法')}</summary>
            <p>${esc(source.section_path||'')} · ${esc(method.text)}</p>
            ${source.status==='permitted'?`<p class="helper">${esc(source.text)}</p>`:'<p class="helper">当前许可限制了这段原文。</p>'}</details>`;
        }).join('');
        const attribution=(row.attribution_changes||[]).map(line=>`<p class="helper">${esc(line)}</p>`).join('');
        return `<div>${observationsShown?'':observationReading(row.observation_actions,detailId('observation',''))}
          ${row.observation_actions?.length&&row.status!=='completed'?`<details class="tight"><summary>查看解释状态</summary><p>${esc(row.headline)}</p></details>`:`<p><strong>${esc(row.headline)}</strong></p>` }
          ${row.statements?.length?`<p>${esc(row.statements[0][1].text)}</p>`:''}${recommendation}
          ${attribution?`<div data-testid="muscle-judgment-attribution-changes">${attribution}</div>`:''}
          ${row.status==='completed'?`<details class="tight"><summary>依据哪些训练</summary>${statements}${records}</details>
            <details class="tight"><summary>知识库如何帮助判断</summary>${sources}</details>`:''}
        </div>`;
      }).join('')}
      </section>`;
  }
  function reviewStatus(view) {
    const status=view.status,job=view.job,busy=['running','slow'].includes(job?.status);
    const locked=['locked','locked_without_review'].includes(status);
    const canRefresh=(!busy||job.phase==='explanation')&&view.plan_revision&&['ready','stale','not_generated'].includes(status);
    const note=locked?(status==='locked'?'已锁定 · 仅回看开练时的记录。':'已锁定 · 本场未生成有效的训练前建议。'):
      status==='unavailable'?'训练前回顾暂不可用，可继续记录。':
      busy&&job.phase!=='explanation'?'回顾准备中，可直接记录。':
      status==='stale'&&view.change==='state'?'状态记录已变化，请核对当前感受后再看建议。':
      status==='stale'&&view.change==='plan'?'本次计划已修改，原回顾已过期。请核对侧别、器械和本组计划。':
      status==='stale'&&view.change==='equipment'?'器械档位已变化，请核对可用重量和单位。':
      status==='stale'?'计划、状态或依据已更新，原回顾已过期。':
      job?.message||(status==='not_generated'?'本场尚未生成回顾，可直接记录。':'');
    const refusal=notice?.kind==='error'&&ui.lastError?.action==='apply_session_review_option';
    return {locked,canRefresh,note:refusal&&status==='stale'?'':note};
  }
  // A signed observation describes history. Only the current live session,
  // in service order (exercise position, then set number), can supply a form.
  const liveItems = () => instances().filter(inst=>!inst.replaced_by_instance_id);
  const recordScope = () => JSON.stringify([current()?.session_uuid||sid(),reviewState().plan_revision]);
  const recordable = (inst,row) => inst && row?.set_uuid && !inst.deleted_at && !inst.replaced_by_instance_id &&
    !row.deleted_at && !row.ended_at && ['draft','in_progress'].includes(row.completion_state) &&
    (row.session_id==null||String(row.session_id)===String(sid())) &&
    (row.session_exercise_id==null||String(row.session_exercise_id)===String(inst.id));
  const planned = row => Object.keys(row.planned||{}).length>0;
  const pendingInput = row => ['load_value','load_unit','reps','duration_s','distance_m','rir','rest_recorded_s'].some(k=>row[k]!=null&&row[k]!=='');
  function chooseRecord(inst,row) {
    if(!activeSession(current())||!inst||row&&!recordable(inst,row))return;
    ui.recordSelection={scope:recordScope(),item:inst.id,set:row?.set_uuid};
  }
  function recordChoices(chosenItem) {
    const items=liveItems();
    const choices=items.flatMap(inst=>sets(inst).filter(row=>recordable(inst,row)).map(row=>({inst,row})));
    const next=rows=>rows.find(({row})=>row.completion_state==='in_progress'||row.started_at)
      ||rows.find(({row})=>ui.drafts[identity(row)]?.dirty)
      ||rows.find(({row})=>pendingInput(row))
      ||rows.find(({row})=>planned(row))||rows[0];
    const first=choices.find(({row})=>planned(row))||choices[0];
    const selected=ui.recordSelection?.scope===recordScope()?ui.recordSelection:null;
    const item=chosenItem?.id??selected?.item;
    const local=choices.filter(({inst})=>inst.id===item);
    const exact=selected?.set&&local.find(({row})=>row.set_uuid===selected.set);
    const target=exact||((chosenItem||!selected?.set)&&next(local))||next(choices);
    // An exercise with no rows needs a separate explicit write. Never create
    // anything while locating a row, including after the last row is deleted.
    const empty=!target&&items.find(inst=>!inst.sets?.length&&!inst.planned?.sets?.length);
    return {target,first,empty};
  }
  function itemPosition(inst) {
    const number=liveItems().indexOf(inst)+1;
    const plan=Boolean(current()?.template_id||current()?.plan_snapshot?.copy_source||sets(inst).some(planned));
    return (plan?'计划':'本场')+'第 '+number+' 项';
  }
  function repeatedItem(inst) {
    return liveItems().filter(other=>displayName(other)===displayName(inst)).length>1;
  }
  function sideName(inst) {
    return ({left:'左侧',right:'右侧'}[inst.condition?.side]||'')+displayName(inst);
  }
  function itemTitle(inst) {
    return sideName(inst)+(repeatedItem(inst)?'（'+itemPosition(inst)+'）':'');
  }
  const roleOf = row => ui.drafts[identity(row)]?.values?.set_type??row.set_type;
  function roleNumber(inst,row) {
    // Keep work ordinals, including gaps after a skip or deletion. Subtract
    // only explicit earlier non-work rows, never an unrecorded position.
    const rows=sets(inst),role=roleOf(row);
    const before=rows.slice(0,rows.indexOf(row));
    if(role!=='work')return 1+before.filter(r=>roleOf(r)===role).length;
    const number=row.set_number??before.length+1,counts=new Map();
    for(const r of rows)counts.set(r.set_number,(counts.get(r.set_number)||0)+1);
    return number-before.filter(r=>['warmup','assessment','other'].includes(roleOf(r))&&
      !r.conflicted&&(r.set_number==null||r.set_number<number&&counts.get(r.set_number)===1)).length;
  }
  function setLabel(inst,row,full=false) {
    const role=roleOf(row),number=roleNumber(inst,row);
    if(role==='work'&&!full&&sets(inst).every(r=>roleOf(r)==='work'))return '第 '+number+' 组';
    return '第 '+number+' 个'+(setTypes[role]||'组（类型待确认）');
  }
  function recordLink(target,alternate=false,limited=false) {
    if(!target)return '';
    const {inst,row}=target;
    const title=(alternate?'原顺序 · ':'')+(limited?'如实记录':'记录')+itemTitle(inst)+setLabel(inst,row);
    return button(alternate?'record-plan':'record-next',esc(title),alternate||limited?'secondary':'primary',
      `data-id="${esc(inst.id)}" data-set-id="${esc(row.set_uuid)}" data-scope="${esc(recordScope())}"`);
  }
  function recentLink(action,label='查看最近实绩') {
    if(!action?.recent_reading?.records?.length)return '';
    return button('recent-sets',esc(label),'secondary',`data-id="${esc(action.instance_id)}"`);
  }
  function reviewLinks(view,inst,position,graph=false) {
    if(!activeSession(current()))return '';
    const {target,first,empty}=recordChoices(ui.view==='advice'?inst:null);
    const action=reviewAction(inst?.id),check=action?.local_applicability;
    const {locked}=reviewStatus(view);
    const stateFirst=!locked&&Boolean(check?.limitations?.length||check?.pending?.length||
      check?.candidate_permitted===false||['restricted','fatigue'].includes(check?.status));
    const planFirst=!locked&&inst&&view.review?.today_reading?.plan_check&&
      view.review.today_reading.instance_id===inst.id;
    const limited=stateFirst||planFirst||view.status==='stale';
    const clarify=check?.checks?.find(c=>c.group==='body_self_report'&&c.observations?.pain==='reported'&&
      c.scope_status!=='unrelated'&&c.scope_status!=='affected'&&c.applicable!==true);
    const answered=check?.observations?.some(o=>o.scope_status==='affected');
    const stateLink=locked?'':button('pre-state',clarify?'核对受影响的动作':answered?'更新今日状态':'核对今日状态',
      stateFirst&&!answered?'primary':'quiet',clarify?`data-id="${esc(clarify.record_id)}"`:'');
    const planLink=planFirst?button('locate-action','核对本场安排',stateFirst?'secondary':'primary',
      `data-id="${esc(inst.id)}"`):'';
    // A plan check and a later observation may have different subjects.
    // Only the read-only history link follows the latter.
    const later=planFirst&&!stateFirst&&view.status==='ready'&&view.review.today_reading.later_observation;
    const subject=later&&focusInstance(later);
    const history=subject?reviewAction(subject.id):action;
    let caption='查看最近实绩';
    if(subject===inst&&later?.set_position)caption='查看'+itemTitle(subject)+' · 原第 '+later.set_position+' 个工作组';
    else if(subject)caption='查看'+displayName(subject)+' · '+itemPosition(subject);
    else if(inst&&target){
      if(inst!==target.inst)caption='查看'+sideName(inst)+' · '+itemPosition(inst);
      else if(position&&(roleOf(target.row)!=='work'||roleNumber(inst,target.row)!==position))
        caption='查看'+itemTitle(inst)+' · 原第 '+position+' 个工作组';
    }
    const other=first&&target?.row!==first.row?recordLink(first,true,limited):'';
    const create=empty?button('new-draft',esc('为'+itemTitle(empty)+'新建空白草稿'),'secondary',
      `data-id="${esc(empty.id)}" data-scope="${esc(recordScope())}" ${pending?'disabled':''}`):'';
    const optionLink=!stateFirst?optionShortcut(target):'';
    // Only the signed applicability of this precise row can move a later
    // plan check beside the evidence. Keep state and current limits first.
    const planLater=later&&graph&&view.review.today_reading.body_summary&&
      target?.row===first?.row&&target&&later.set_uuid!==target.row.set_uuid&&
      view.review.today_reading.groups.some(g=>g.instance_id===target.inst.id&&
        g.set_uuid===target.row.set_uuid&&g.revision===target.row.revision&&!g.change&&
        ['inside','ceiling','floor','exact'].includes(g.panel?.relation));
    if(graph==='history')return `<div class="history-link">${planLater?planLink:''}${recentLink(history,caption)}</div>`;
    if(graph)return `<div class="review-links" data-testid="record-controls">
      ${stateFirst?stateLink:''}${planLater?'':planLink}${recordLink(target,false,limited&&!planLater)}${other}${create}${optionLink}
      ${!stateFirst&&!view.review.today_reading.body&&!view.review.today_reading.body_summary?stateLink:''}
    </div>`;
    return `<div class="review-links" data-testid="record-controls">
      ${stateFirst?stateLink:''}${planLink}${recordLink(target,false,limited)}${other}${create}${optionLink}
      ${recentLink(history,caption)}${stateFirst?'':stateLink}</div>`;
  }
  function focusInstance(today) {
    const named=instance(today?.instance_id);
    if(named&&!named.replaced_by_instance_id)return named;
    return today?null:liveItems()[0];
  }
  // Current navigation is not part of a frozen review. Historical or locked
  // copies must not acquire a new instruction from the session on screen.
  function recordOrder(today) {
    const inst=focusInstance(today),check=reviewAction(inst?.id)?.local_applicability;
    if(!activeSession(current())||!inst||(today.plan_check&&!today.plan_comparison)||check?.limitations?.length||check?.pending?.length||
       check?.candidate_permitted===false||['restricted','fatigue'].includes(check?.status))return '';
    const {target,first}=recordChoices();
    if(!target||!first||!planned(first.row))return '';
    const label=itemTitle(target.inst)+setLabel(target.inst,target.row);
    if(target.row!==first.row)return '当前记录入口指向'+label+'。需要时可用“原顺序”返回计划。';
    const position=today.set_position;
    if(!sets(inst).some(row=>recordable(inst,row)&&roleOf(row)==='work'&&
        (!position||roleNumber(inst,row)===position)))return '';
    if(inst!==target.inst)return '按计划先记录'+label+'。轮到'+itemTitle(inst)+'时再核对。';
    if(position&&(roleOf(target.row)!=='work'||roleNumber(inst,target.row)<position))
      return '按计划先记录'+label+'。轮到第 '+position+' 个工作组时再核对。';
    return '';
  }
  function reviewReasons(today,live=false) {
    if(!today?.reason&&!today?.reassess)return '';
    const update=today.reassess?`<p data-testid="review-reassessment">${esc(today.reassess)}</p>`:'';
    return `${live?update:''}
      <details class="review-reasons"><summary>为何先看这个动作</summary>
      ${today.reason?`<p>${esc(today.reason)}</p>`:''}
      ${live?'':update}</details>`;
  }
  function recordedRest(point) {
    if(!Object.hasOwn(point,'rest_recorded_s'))return '';
    const method=({manual:'手记',timer:'计时器',stopwatch:'秒表'})[point.rest_recorded_method]||point.rest_recorded_method;
    const actual=point.rest_recorded_s==null?'实际休息未填':'实际休息 '+point.rest_recorded_s+' 秒'+(method?'（'+method+'）':'');
    const protocol=point.rest_protocol,interval=point.rest_actual_s;
    const values=[actual];
    if(protocol&&protocol!=='unknown')values.push('约定 '+String(protocol).replace(/^(\d+)s$/,'$1 秒'));
    if(interval!=null&&point.rest_derivation)values.push('时刻推算 '+interval+' 秒');
    return ' · '+values.join(' · ');
  }
  function groupEvidence(groups) {
    if(!groups?.length)return '';
    return `<details data-testid="review-groups"><summary>逐组核对计划与原记录</summary>
      ${groups.map(group=>`<details class="tight" data-testid="review-group"
        data-instance-id="${esc(group.instance_id)}" data-position="${esc(group.set_position)}"
        data-set-id="${esc(group.set_uuid)}" data-revision="${esc(group.revision)}">
        <summary>${esc(group.label)}</summary>
        ${[group.plan,group.comparison,group.change,group.course,group.effort,group.previous]
          .filter(Boolean).map(line=>`<p>${esc(line)}</p>`).join('')}
        ${(group.points||[]).map(point=>{
          const id=point.id||point.record_refs?.[0];
          const row={...point,load_value:point.recorded_load,load_unit:point.recorded_unit};
          return `<article class="recent-set" data-source-id="${esc(id)}" data-revision="${esc(point.revision)}">
            <p>${point.occurred_at?date(point.occurred_at,true):esc(point.date)} · 原第 ${esc(point.position??group.set_position)} 个工作组</p>
            <p>${observation(row)}${esc(recordedRest(point))}</p>
            <p class="helper evidence-refs">场次 ${esc(point.session_id)} · 原组 ${esc(id)} · 修订 ${esc(point.revision)}</p>
          </article>`;
        }).join('')}
      </details>`).join('')}
    </details>`;
  }
  // Geometry only. Binding, comparability and relation to the plan all come
  // from this signed working set, never from the visible order or name.
  function rangeMark(panel) {
    const lo=panel.target.reps_min,hi=panel.target.reps_max,x=panel.previous?.value;
    if(!panel.relation||![lo,hi,x].every(Number.isFinite))return '';
    const space=Math.max(1,Math.ceil((hi-lo)/2));
    const a=Math.max(0,Math.min(lo,x)-space),b=Math.max(hi,x)+space;
    const percent=v=>100*(v-a)/(b-a);
    const ticks=lo===hi?[lo]:percent(hi)-percent(lo)<22?[]:[lo,hi];
    return `<span class="range-mark" aria-hidden="true" data-testid="review-range"
      data-lower="${lo}" data-upper="${hi}" data-value="${x}">
      <span class="range-line"><i style="left:${percent(lo)}%;right:${100-percent(hi)}%"></i>
        <b style="left:${percent(x)}%"></b></span>
      ${ticks.length?'':`<span style="left:50%">${lo}–${hi}</span>`}
      ${ticks.map(v=>`<span style="left:${percent(v)}%">${v}</span>`).join('')}</span>`;
  }
  function originalTable(group,task) {
    const history=group.points||[];
    // A signed observation refers to its own endpoints, not the first row
    // in the history. Leave the full working-set timeline under “逐组核对”.
    const refs=task?.records?.length?task.records.map(record=>history.find(p=>
      p.id===record.id&&p.revision===record.revision&&p.position===group.set_position&&
      (!record.session_exercise_id||p.session_exercise_id===record.session_exercise_id))):history;
    if(!refs.length)return '';
    if(refs.some(p=>!p))return '<p>原组或修订不匹配，暂不展示对照。请逐组核对历史记录。</p>';
    const year=new Set(refs.map(p=>p.date.slice(0,4))).size>1;
    return `<div class="source-rows">
      <table><caption>${esc(group.label)} · ${task?'本次判断依据':'历史实绩'}</caption>
      <thead><tr><th>结束</th><th>负荷</th><th>实绩</th><th>自报</th></tr></thead>
      <tbody>${refs.map(p=>`<tr data-source-id="${esc(p.id)}" data-revision="${esc(p.revision)}">
        <th scope="row">${year?esc(p.date.slice(0,4))+'<br>':''}<span>${esc(p.date.slice(5).replace('-','/'))}</span><br><span>${esc(p.local_time)}</span></th>
        <td>${p.recorded_load!=null?esc(loadReading(p.recorded_load,p.recorded_unit)):'未填'}</td>
        <td><b>${p.value!=null?esc(p.value+' '+p.unit):'未填'}</b></td>
        <td>${effortLabel(p)}</td>
      </tr>`).join('')}</tbody></table>
      ${refs.map(p=>`<p>${esc(p.date)} 结束 ${esc(p.local_time)}${esc(recordedRest(p))}
        ${p.prior_completed_work_sets!=null?' · 此前已完成 '+esc(p.prior_completed_work_sets)+' 个工作组':''}</p>`).join('')}
      ${task?'':`<p>${esc(group.course)}</p>`}
      <p>${esc(group.plan)}</p>
      <details><summary>原组与修订</summary>
        ${group.equipment?`<p class="evidence-refs">器械 · ${esc(group.equipment)}</p>`:''}
        ${group.protocol?`<p class="evidence-refs">执行约定 · ${esc(JSON.stringify(group.protocol))}</p>`:''}
        ${refs.map(p=>`<p class="evidence-refs">${esc(p.occurred_at)} · 场次 ${esc(p.session_id)}
        · 实例 ${esc(p.session_exercise_id)} · 原组 ${esc(p.id)} · 修订 ${esc(p.revision)}
        · 开始 ${esc(p.set_started_at||'未填')} · 可见 ${esc(p.available_at||'待核对')}</p>`).join('')}
        ${(task?.sources||[]).map(s=>`<p class="evidence-refs">${s.kind==='week'?'周报':'月报'} · ${esc(s.source_id)}
          · 截至 ${esc(s.cutoff_time)}${s.issued_at?' · 签发 '+esc(s.issued_at):''}</p>`).join('')}
        ${task?.origin?`<p class="evidence-refs">最初关注 · ${esc(task.origin.source_id)} · 截至 ${esc(task.origin.cutoff_time)}</p>
          ${[task.origin.preceding_record,task.origin.baseline].filter(Boolean).map(p=>`
            <p class="evidence-refs">${esc(p.date)} · ${esc(p.value)} 次 · 原组 ${esc(p.id)} · 修订 ${esc(p.revision)}</p>`).join('')}`:''}
      </details>${button('close-source','返回','secondary full')}
    </div>`;
  }
  function comparisonPanel(target,group,compact=false) {
    const title=itemTitle(target.inst),role=setLabel(target.inst,target.row);
    if(!group?.panel)return `<h3>${I('dumbbell')} ${esc(title+' · '+role)}</h3>
      <p>${esc(targetText(target.row.planned)||'没有明确的本组目标，按实际情况记录。')}</p>`;
    const panel=group.panel,plan=panel.target,last=panel.previous;
    const mark=rangeMark(panel),source=originalTable(group);
    const effort=last&&group.points?.find(p=>p.id===last.id&&p.revision===last.revision);
    const reserve=effort&&(effort.rir!=null||effort.rir_interval)?' · 自报 '+effortLabel(effort):'';
    const content=`${compact?'':`<span class="panel-title"><strong>${I('dumbbell')} ${esc(title)}</strong>
        ${source?`<span>看原组 ${I('next')}</span>`:''}</span>`}
      <span class="panel-values">
        <span><span>今天计划 · ${esc(role)}</span>
          <b>${esc(targetQuantity(plan)||'未定目标')}</b>
          <span>${esc(panel.load)}${plan.rir!=null?'<span class="reserve-label">计划余力 '+esc(plan.rir)+' 次</span>':''}</span></span>
        <span><span>上次实绩${last?' · '+esc(last.date.slice(5).replace('-','/')):''}</span>
          <b>${last?esc(last.value+' '+last.unit):'暂无'}</b>
          <span>${last?esc(panel.relation&&panel.load===last.load?loadReading(plan.load_value,plan.load_unit):last.load):'没有可确认的原组'}${reserve}</span></span>
      </span>
      <span class="plan-range">${mark}
        ${panel.caption?`<span class="plan-caption">${mark&&!compact?'圆点为上次实绩，':''}${esc(panel.caption)}</span>`:''}
      </span>
      ${compact&&source?`<span class="source-link">看原组 ${I('next')}</span>`:''}`;
    return source?`<details class="operand-sheet" id="source-${esc(group.set_uuid)}">
        <summary data-testid="review-pair" ${compact?`aria-label="${esc(title+' · '+group.current+' '+panel.caption+' 看原组')}"`:''} data-set-id="${esc(group.set_uuid)}" data-instance-id="${esc(group.instance_id)}"
           data-revision="${esc(group.revision)}" data-previous="${esc(last?.id)}">${content}</summary>${source}
      </details>`:content;
  }
  function otherCheck(task,group,heading) {
    if(!group)return '';
    const compact=Object.hasOwn(task,'relation');
    const previous=compact&&task.kind==='fall'?task.previous:'';
    const prior=task.recorded_sets||task.preceding_sets||[];
    const rows=prior.length?`<div class="prior-work">
      <p>${esc(task.recorded_sets?'按上次组序汇总，实际先后待核实。':task.previous)}</p>
      ${prior.map(p=>`<span data-source-id="${esc(p.id)}" data-revision="${esc(p.revision)}">第 ${esc(p.position)} 组 ${esc(p.value)} 次</span>`).join(' · ')}
    </div>`:'';
    return `<details class="decision-tile operand-sheet" id="watch-${esc(task.set_uuid)}">
      <summary data-testid="review-later" data-set-id="${esc(task.set_uuid)}" data-instance-id="${esc(task.instance_id)}">
        <span class="panel-title"><strong>${I('flag')} ${heading}${esc(task.label)}${compact?'第 '+esc(task.set_position)+' 组':''}</strong>${I('next')}</span>
        ${task.context?`<span class="watch-current">${esc(task.context)}</span>`:''}
        <span class="later-values">${esc(task.load)}${compact?'':' · 第 '+esc(task.set_position)+' 组'}
          <b>${esc(task.sequence)}</b>
          ${compact&&task.planned_rir!=null?`<span>计划余力 ${esc(task.planned_rir)} 次</span>`:''}</span>
        <span class="later-note">${esc(previous)}${task.preceding_change?'先核对前序完成量。':''}${esc(task.prompt)}</span>
      </summary>${originalTable(group,task)}${rows}
      ${task.sources?.length?`<p class="helper">依据 · ${task.sources.map(s=>
        (s.kind==='week'?'周报':'月报')+'截至 '+date(s.cutoff_time,true)).join('、')}</p>`:''}
      </details>`;
  }
  function sleepPanel(today,link) {
    const s=today.sleep,brief=today.body_summary;
    if(brief){
      const reading=`<span class="body-value"><strong>${I('moon')} ${esc(brief.reading)}</strong>
        ${today.body?`<span>看依据 ${I('next')}</span>`:''}</span>
        ${brief.reference?`<span>${esc(brief.reference)}</span>`:''}
        ${brief.note?`<span>${esc(brief.note)}</span>`:''}`;
      return `<section class="brief-state" data-testid="review-body">
        ${today.body?`<details class="operand-sheet">
          <summary>${reading}</summary>
          <p>${esc(today.body)}</p>
          ${s?`<p>参照日期 · ${esc(s.baseline_dates.join('、'))}</p>
            <p class="evidence-refs">本次 · ${esc(s.current_source_ids.join('、'))}。参照 · ${esc(s.baseline_source_ids.join('、'))}</p>`:''}
        </details>`:reading}
      </section>`;
    }
    if(!today.body)return '';
    if(!s)return `<div class="decision-tile" data-testid="review-body">${esc(today.body)}${link}</div>`;
    const label=v=>{
      const m=Math.round(v);
      return (m>=60?Math.floor(m/60)+' 时 ':'')+String(m%60).padStart(2,'0')+' 分';
    };
    const diff=s.value-s.baseline_median;
    const delta=diff?(diff<0?'少 ':'多 ')+Math.abs(diff)+' 分':'相同';
    return `<section class="decision-tile state-panel" data-testid="review-body">
      <div class="panel-title"><strong>${I('moon')} 练前状态</strong>${link}</div>
      <div class="sleep-values"><div>主睡眠<b>${esc(label(s.value))}</b></div>
        <strong>${esc(delta)}</strong><div>同源 ${esc(s.baseline_daily_n)} 晚中位数<b>${esc(label(s.baseline_median))}</b></div></div>
      <details><summary>单晚不能判断恢复 · 看参照</summary>
        <p>${esc(today.body)}</p><p>日期 · ${esc(s.baseline_dates?.join('、'))}</p>
        <p class="evidence-refs">本次 · ${esc(s.current_source_ids?.join('、'))}。参照 · ${esc(s.baseline_source_ids?.join('、'))}</p>
      </details></section>`;
  }
  function otherObservations(tasks,groups,current) {
    const subjects=new Map();
    const watchBySet=new Map(tasks.map(t=>[t.set_uuid,t]));
    for(const g of groups){
      if(g===current)continue;
      const task=watchBySet.get(g.set_uuid);
      if(!task&&!['above','below'].includes(g.panel?.relation))continue;
      const id=g.instance_id;
      if(!subjects.has(id))subjects.set(id,{label:task?.label||(instance(id)?itemTitle(instance(id)):g.label),rows:[]});
      subjects.get(id).rows.push(task?otherCheck(task,g,'同时核对'):
        `<details id="range-${esc(g.set_uuid)}" class="decision-tile operand-sheet"><summary>${esc(g.comparison+g.panel.caption)}</summary>
          ${originalTable(g)}</details>`);
    }
    return [...subjects].map(([id,{label,rows}])=>`
      <details id="more-${esc(id)}" class="more-checks" data-testid="review-other" data-instance-id="${esc(id)}">
        <summary>其他关注 · ${esc(label)} · ${rows.length} 组</summary>${rows.join('')}
      </details>`).join('');
  }
  function decisionPanel(view,today,inst,target,first) {
    const groups=today.groups||[];
    // A stopped warm-up can belong to a later item than the next editable
    // row. Keep its signed plan and evidence together. The record button
    // continues to follow the user's independent selection.
    const history=reviewAction(inst?.id)?.history;
    const own=history?.restriction_records?.some(r=>r.session_exercise_id===inst?.id);
    if(own){
      const focus=groups.find(g=>g.instance_id===inst.id&&g.set_position===today.set_position);
      const row=focus&&sets(inst).find(r=>r.set_uuid===focus.set_uuid&&r.revision===focus.revision);
      if(row)target={inst,row};
    }
    const selected=target.row;
    const work=roleOf(selected)==='work';
    const group=work&&groups.find(g=>g.instance_id===target.inst.id&&g.set_uuid===selected.set_uuid&&
      g.revision===selected.revision&&g.set_position===roleNumber(target.inst,selected));
    const other=today.checks.filter(t=>t.set_uuid!==selected.set_uuid);
    const currentTask=group&&today.checks.find(t=>t.set_uuid===group.set_uuid);
    const state=reviewAction(inst?.id)?.local_applicability;
    const blocked=Boolean(state?.limitations?.length||state?.pending?.length||state?.candidate_permitted===false||
        ['restricted','fatigue'].includes(state?.status));
    const link=blocked?'':button('pre-state','核对今日状态','quiet');
    const unrelated=state?.observations?.some(o=>o.scope_status==='unrelated');
    const hint=blocked?'':unrelated?'已确认所报不适与本动作无关，仍需核对疲劳与热身反应。':today.state==='conditional'?'自评无相关不适、不疲劳，热身如常再对照。':'先核对疲劳、不适和热身反应。';
    const order=today.body_summary&&today.state==='verify'?'':recordOrder(today);
    const subject=itemTitle(target.inst);
    const compact=Boolean(today.body_summary);
    const manual=first&&selected!==first.row;
    const label=other.length===1?(other[0].instance_id===target.inst.id?'第 '+other[0].set_position+' 组':other[0].label):'';
    const title=blocked?(state?.status==='history_pending'?'核对历史记录与本场状态':'先核对当天状态'):today.plan_check&&!compact?'先核对本场安排':
      manual?'继续记录'+subject:'先记'+subject+(compact?' · '+setLabel(target.inst,selected):label?'，稍后看'+label:'');
    const ordinary=group?.panel?.relation&&!currentTask&&!blocked&&group.points.length>1;
    const verify=group&&!blocked&&!group.panel.relation&&group.points.length&&today.state==='verify';
    const info=!group?.panel||group.panel.relation||group.change||today.alert?'':compact&&today.later_observation?group.previous:today.action;
    const primary=other[0];
    const watchGroup=primary&&groups.find(g=>g.set_uuid===primary.set_uuid);
    const heading=manual?'另需关注':primary?.record_delta||primary?.missing_start?'上次关注':'稍后看';
    const next=compact?(primary?otherCheck(primary,watchGroup,heading):''):
      other.map(task=>otherCheck(task,groups.find(g=>g.set_uuid===task.set_uuid),heading)).join('');
    const more=compact?otherObservations(other.slice(1),groups.filter(g=>g!==watchGroup),group):'';
    const activity=today.activity?`<p data-testid="review-dates">${esc(today.activity)}</p>`:'';
    const route=order?`<p data-testid="record-order">${esc(order)}</p>`:'';
    const safety=compact&&!blocked?today.body_summary.state:hint;
    const reminder=currentTask?(currentTask.kind==='fall'?'不追此前高点。':'')+currentTask.prompt:'';
    return `<div class="today-reading decisions${compact?' plan-first':''}" data-testid="today-reading" data-instance-id="${esc(inst?.id)}">
      <h3 data-testid="review-headline">${esc(title)}</h3>
      ${manual?route:''}
      <div class="decision-grid">
        <section class="decision-tile plan-panel">
          ${today.alert?`<p class="decision-alert" data-testid="review-alert">${esc(today.alert)}</p>`:''}
          ${own&&(target.inst.id!==inst.id||!group?.panel?.previous)?`<p>${esc(today.current_plan||'本项未设工作组目标')}</p>`:comparisonPanel(target,group,compact&&!blocked)}
          ${own?restrictedHistory(history,inst):''}
          ${ordinary&&!compact?`<p class="watch-current">最近 · ${esc(group.course)}</p>`:''}
          ${verify?`<p>本场条件待核对 · ${esc(group.course)}。</p>`:''}
          ${info&&!verify?`<p>${esc(info)}</p>`:''}
          ${compact?sleepPanel(today,link):''}
          ${safety?`<p data-testid="review-safety">${esc(safety)}</p>`:''}
          ${reminder?`<p class="watch-current">${esc(currentTask.sequence+' · '+reminder)}</p>`:''}
          ${reviewLinks(view,inst,today.set_position,true)}
        </section>
        ${next||activity||more||!compact&&today.body?`<div class="review-side">${next}${activity}${more}${compact?'':sleepPanel(today,link)}</div>`:''}
      </div>
      ${!manual?route:''}
      ${today.effort_observations?.length?`<div class="decision-tile reserve-task">
        <strong>自报余力 · 同次数</strong>
        ${groups.filter(g=>g.effort).map(g=>`<p>${esc(g.effort)}</p>`).join('')}
        <p>一起记余力和实际休息，看变化是否重复。</p></div>`:''}
      ${today.history_notice?`<p>${esc(today.history_notice)}</p>`:''}
      ${today.reassess?`<p data-testid="review-reassessment">${esc(today.reassess)}</p>`:''}
      <div class="review-evidence-links">${compact?link:''}${reviewLinks(view,inst,today.set_position,'history')}</div>
      <details class="review-reasons" data-testid="review-signed"><summary>查看签发原文与判断依据</summary>
        ${(Object.hasOwn(today,'activity')?
          ['current_plan','headline','action','activity','group_changes','brief','body','followup','reason']:
          ['headline','action','current_plan','group_changes','brief','body','followup','reason']).map(k=>
          today[k]?`<p data-reading-key="${k}">${esc(today[k])}</p>`:'').join('')}
      </details>
      ${groupEvidence(groups)}
    </div>`;
  }
  function todayReading(view) {
    const review=view.review,today=review?.today_reading,inst=focusInstance(today);
    if(reviewStatus(view).locked&&activeSession(current())){
      const {target}=recordChoices();
      if(target){
        const {inst:item,row}=target;
        return `<div class="in-session" data-testid="current-record">
          <h3>${esc(itemTitle(item)+setLabel(item,row,true))}</h3>
          ${recordBasis(item,row,true)}
          ${reviewLinks(view,item,roleNumber(item,row))}
        </div>`;
      }
      return '<p>已没有待填组。核对本次记录后可以结束训练。</p>';
    }
    if(!today)return `${trainingState(review?.actions)}${reviewLinks(view,inst)}`;
    const check=reviewAction(inst?.id)?.local_applicability;
    const limited=Boolean(check?.limitations?.length||check?.pending?.length||check?.candidate_permitted===false||today.plan_check);
    const ready=view.status==='ready';
    const order=ready?recordOrder(today):'';
    // With two recording routes, distinguish their recent sets before
    // asking the user to choose. Restrictions and the actual plan stay first.
    const {target,first}=recordChoices();
    if(ready&&activeSession(current())&&target&&Array.isArray(today.checks))
      return decisionPanel(view,today,inst,target,first);
    const compareRoutes=ready&&!limited&&first&&target&&first.row!==target.row;
    const brief=today.brief?`<p data-testid="review-brief">${esc(today.brief)}</p>`:'';
    const action=ready&&today.action?`<p data-testid="review-action">${esc(today.action)}</p>`:'';
    return `<div class="today-reading" data-testid="today-reading" data-instance-id="${esc(inst?.id)}">
      ${limited?action:''}
      ${ready?`<p data-testid="record-order" ${order?'':'hidden'}>${esc(order)}</p>`:''}
      <h3 data-testid="review-headline">${esc(today.headline)}</h3>
      ${limited?'':action}
      ${today.current_plan?`<p data-testid="review-current-plan">${esc(today.current_plan)}</p>`:''}
      ${today.group_changes?`<p data-testid="review-group-changes">${esc(today.group_changes)}</p>`:''}
      ${ready&&today.body?`<p data-testid="review-body">${esc(today.body)}</p>`:''}
      ${compareRoutes?brief:''}
      ${reviewLinks(view,inst,today.set_position)}
      ${compareRoutes?'':brief}
      ${today.other_evidence?`<p data-testid="review-other-evidence">${esc(today.other_evidence)}</p>`:''}
      ${today.followup?`<p data-testid="review-followup"><strong>往期跟进</strong> · ${esc(today.followup)}</p>`:''}
      ${ready?reviewReasons(today,true):''}
      ${groupEvidence(today.groups)}
      </div>`;
  }
  function observationSections(review) {
    const sections=review?.observations;
    if(!sections)return '';
    const section=(key,label)=>sections[key]?.length?
      `<section class="observation-section" data-testid="observations-${key}"><h3>${label}</h3>
         ${observationReading(sections[key],`review-${key}-`)}</section>`:'';
    return section('followup','往期问题跟进')+section('direct','本场从训练历史看到的记录');
  }
  function reviewSummary() {
    const view=reviewState(),review=view.review,status=view.status;
    if(!status)return '';
    const {locked,canRefresh,note}=reviewStatus(view),today=review?.today_reading;
    const coverage=review?.muscle_coverage;
    const coverageLine=coverage?.message||(coverage?.status==='unavailable'?
      '肌群映射尚未审核，暂不能计算直接组和间接组':'');
    const comparable=coverage?.directional_exercises??coverage?.comparable_exercises??[];
    const singleExercise=comparable.length===1&&(review?.target_performance?.targets||[]).length<=1?comparable[0].exercise_name:null;
    const historical=view.historical_review,boundary=view.binding?.boundary,recent=review?.recent_training;
    const detail=review?`
      ${locked&&today?.action?`<p>开练时的提示 · ${esc(today.action)}</p>
        ${today.body?`<p>开练时的身体记录 · ${esc(today.body)}</p>`:''}${reviewReasons(today)}`:''}
      ${today?trainingState(review.actions):''}
      ${observationSections(review)}
      ${singleExercise?`<p class="helper" data-testid="review-single-exercise-coverage">可比训练记录仅覆盖${esc(singleExercise)}，肌群层面的证据有限。</p>`:''}
      ${targetPerformanceReading(review.target_performance,review.labels)}
      ${review.actions?.length?`<p class="helper" data-testid="review-action-order">动作顺序 · ${esc(review.actions.map(action=>action.exercise_name).join(' → '))}</p>`:''}
      ${coverageLine?`<p class="helper" data-testid="review-muscle-coverage">${esc(coverageLine)}</p>`:''}
      ${muscleCoverageReading(coverage,review.labels)}
      ${recent?.latest?`<p class="helper">距上次已记录训练 ${esc(Math.round(recent.elapsed_hours))} 小时 · ${date(recent.latest.ended_at)}</p>`:''}
      ${review.goals&&(review.goals.outcome_status!=='unspecified'||review.goals.muscle_target_ids?.length)?
        `<details class="tight"><summary>本场训练目标</summary>${goalReading(review.goals,review.labels)}</details>`:''}
      ${!locked&&!(review.actions||[]).some(action=>reviewOptions(action).length)?
        `<p class="helper" data-testid="review-no-candidate">${esc(noCandidateReading(review.actions||[]))}</p>`:''}
      ${review.body_reading?.length?`<details class="tight"><summary>训练前身体记录</summary>${bodyReading(review)}</details>`:''}
      ${muscleJudgmentReading(review.muscle_judgment_reading,locked,Boolean(review.observations),review.explanation_attached)}`:'';
    return `<section class="form-panel session-review" data-testid="session-review" data-review-status="${esc(status)}"
        data-review-id="${esc(review?.review_id||'')}">
      <div class="row between wrap"><h2>${locked&&activeSession(current())?'当前记录':'训练前回顾'}</h2>
        ${review?.cutoff_time?`<small>${locked?'开练时版本':'记录截止'} · ${date(review.cutoff_time,true)}</small>`:''}
      </div>
      ${note?`<p class="tight" role="status">${esc(note)}</p>`:''}
      ${boundary?.kind==='session_ended_without_work_boundary'
        ?`<p class="helper" data-testid="review-close-timing">实际结束 ${boundary.ended_at?date(boundary.ended_at,true):'时间未能核实'} · 记录保存 ${date(boundary.recorded_at,true)}</p>`:''}
      ${review?.reading_permission&&review.reading_permission!=='permitted'?'<p class="helper">当前权限限制了原回顾的建议与依据。</p>':''}
      ${!locked?liveItems().flatMap(inst=>sets(inst).filter(r=>r.adopted_from).map(r=>
        `<div class="decision-tile" id="review-plan-adoption-${esc(r.set_uuid)}" tabindex="-1"
            data-testid="adopted-plan" data-set-id="${esc(r.set_uuid)}">
          <h3>${esc(itemTitle(inst))} · ${esc(setLabel(inst,r,true))}</h3>
          <p>${esc(planScope(inst.condition?.side,inst.equipment_instance_label,inst.equipment_label))}</p>
          ${r.adopted_scope&&(r.adopted_scope.changed||roleOf(r)!=='work'||
            r.adopted_scope.position!==roleNumber(inst,r))?`<p class="warning-line">采纳时为${esc(planScope(r.adopted_scope.side,r.adopted_scope.equipment))}，当时第 ${esc(r.adopted_scope.position??'—')} 个工作组。条件已变，请重新核对。</p>`:''}
          <p><strong>当前计划（已采纳）</strong> · ${esc(targetText(r.planned))}</p>
          <p>采纳前 · ${esc(targetText(r.adopted_from))}</p></div>`)).join(''):''}
      ${canRefresh&&status==='stale'?button('refresh-advice','重新核对本场','primary tight'):''}
      ${todayReading(view)}
      ${detail?`<details data-testid="review-detail"><summary>其他动作、状态与依据</summary>${detail}</details>`:''}
      ${historical?`<details class="tight"><summary>查看旧回顾 · ${date(historical.cutoff_time,true)}</summary>
        ${historical.today_reading?`<h3>${esc(historical.today_reading.headline)}</h3>
          <p>${esc(historical.today_reading.brief)}</p><p>${esc(historical.today_reading.followup)}</p>
          <p>原签发提示 · ${esc(historical.today_reading.action)}</p>
          ${historical.today_reading.body?`<p>原签发身体记录 · ${esc(historical.today_reading.body)}</p>`:''}
          ${reviewReasons(historical.today_reading)}${groupEvidence(historical.today_reading.groups)}`:''}
        ${trainingState(historical.actions)}
        ${muscleJudgmentReading(historical.muscle_judgment_reading,true)}
        ${(historical.actions||[]).map(action=>`<h3>${esc(action.exercise_name)}</h3>${planReading(action.original_plan)}
          <p class="helper">${esc(historyLabel(action.history||{}))}</p>
          ${(action.history?.records||[]).map(row=>`<p>第 ${esc(row.set_number??'—')} 组 · ${observation(row)}</p>`).join('')}`).join('')}
      </details>`:''}
      ${canRefresh&&status!=='stale'?button('refresh-advice',status==='ready'?'刷新本场回顾':'重新核对本场','quiet'):''}
    </section>`;
  }

  function resultSummary(s,list,all) {
    const actual=all.filter(r=>['completed','aborted','failed'].includes(r.completion_state));
    const last=actual.map(r=>r.ended_at||r.started_at).filter(Boolean).sort((a,b)=>Date.parse(b)-Date.parse(a))[0];
    const counts=[
      ['已完成',actual.filter(r=>r.completion_state==='completed').length],
      ['中止',actual.filter(r=>r.completion_state!=='completed').length],
      ['跳过',all.filter(r=>r.completion_state==='skipped').length],
      ['未完成',all.filter(r=>['draft','in_progress'].includes(r.completion_state)).length],
    ].filter(([,n],i)=>n||!i).map(([label,n])=>label+' '+n+' 组').join(' · ');
    const lines=[],alerts=[],decreases=[],watch=[],completedWork=[];
    for(const inst of list){
      const basis=inst.load_label||'重量口径待核对';
      for(const row of sets(inst)){
        const id=row.set_uuid,status=row.completion_state;
        const title=itemTitle(inst)+setLabel(inst,row);
        const context=reviewState().set_context?.[id];
        const delta=context?.reps_difference;
        const before=context?.previous;
        const done=status==='completed',stopped=status==='aborted'||status==='failed';
        const limited=stopped||row.pain_flag===true||row.pain_flag===1||row.stop_reason==='pain'||
          row.stop_reason==='technical_limit'||['technique_limited','invalid','restricted'].includes(row.quality_status);
        const change=delta==null?'':delta===0?'持平':(delta>0?'多 ':'少 ')+Math.abs(delta)+' 次';
        const notice=[stopped?'中止':'',row.pain_flag===true||row.pain_flag===1||row.stop_reason==='pain'?'不适':'',
          row.stop_reason==='technical_limit'||['technique_limited','invalid','restricted'].includes(row.quality_status)?'动作受限':''].filter(Boolean);
        let value='';
        if(done||stopped){
          const check={title,inst,row};
          if(done&&row.set_type==='work')completedWork.push(check);
          value=(done&&before?`<span>最近可比 ${date(before.ended_at)} · ${observation(before)}<br>本次 </span>`:'')+observation(row);
          if(row.rest_recorded_s!=null)value+=' · 组前实休 '+esc(row.rest_recorded_s)+' 秒';
          if(limited)alerts.push(check);
          else if(delta<0)decreases.push(check);
          else if(context?.watch)watch.push(check);
        }else if(status==='skipped')value='已跳过 · 未做';
        else value=pendingInput(row)?'草稿未完成 · '+observation(row):'仍待记录 · 未填实绩';
        const state=notice.join('、')||change||(done?'已完成':'');
        lines.push(`<li data-result-set="${esc(id)}" data-revision="${esc(row.revision)}">
          <div><strong>${esc(title)}</strong> · ${esc(basis)}
          ${state?`<b>${esc(state)}</b>`:''}
          <div>${value}</div>
          ${context?.reason&&done&&!change?`<small>${esc(context.reason)}</small>`:''}</div>
          ${s.deleted_at?'':button('set-details','核对/更正本次','quiet',
            `data-id="${esc(id)}" aria-label="核对/更正本次 · ${esc(title)}"`)}
        </li>`);
      }
    }
    const next=alerts[0]||decreases[0]||watch[0]||completedWork[0];
    const missing=next?.inst.condition?.missing_comparability_fields||[];
    const labels=missing.map(key=>key==='mechanically_relevant_settings'?'动作设置':freeFields[key]||'动作条件');
    const message=!next?'未记录完成的工作组，可先核对本次实记。':alerts.length?
      '下次先核对'+next.title+'的限制和当天感受。':labels.length?
      '下次练'+next.title+'时，核对'+labels.join('、')+'，再记录实际值。':
      roleNumber(next.inst,next.row)===1?
      '下次练'+next.title+'时，记下实际完成量和自报余力，再与这组对照。':
      '下次练'+next.title+'时，记一下组前休息多久，再对照这组的实绩和余力。';
    return `<section id="session-result" class="session-result form-panel" data-testid="session-result">
      <h2>${s.deleted_at?'已删除的训练':s.session_status==='aborted'?'本次训练中止':'本场记录'}</h2>
      <p>${esc(counts)}</p>
      <small>开练 ${date(s.started_at,true)} · 末组实记 ${last?date(last,true):'时间未填'} · 结束 ${date(s.ended_at,true)}</small>
      ${s.deleted_at?'':`<div class="result-next"><span>本场提示 · ${esc(message)}</span>
        ${s.started_at?button('week-review','看本周变化','secondary'):''}</div>`}
      <ul>${lines.join('')}</ul>
    </section>`;
  }
  function workout(detail=false){const s=current();if(!s)return {top:`${back('home')}<h1>读取训练</h1>`,body:'<div class="empty">请选择一场训练，或回到首页开始。</div>'};
    const list=instances(), all=list.flatMap(sets),done=all.filter(x=>x.completion_state==='completed').length;
    if(!list.some(x=>String(x.id)===String(ui.expanded))&&list.length)ui.expanded=list[0].id;
    return {top:`${back('home')}<div class="title">${detail?`<h1>${esc(s.name||'自由训练')}</h1>`:button('rename',esc(s.name||'自由训练')+' '+I('edit'),'session-name','aria-label="修改训练名称"')}<div class="caption"><span data-clock="session">${elapsed(s.started_at,s.ended_at)}</span> · 已记 ${done} 组 · ${list.length} 个动作</div></div>${detail?button('session-more',I('more'),'icon','aria-label="历史训练更多操作"'):button('open-finish','结束训练','end-button','data-testid="end-training"')}`,body:`${s.plan_snapshot?.copy_source?`<div class="readonly-note" data-testid="copied-source">沿用 ${esc(s.plan_snapshot.copy_source.name)} · ${date(s.plan_snapshot.copy_source.started_at)} 的逐组安排。${button('open-copy-source','查看上次训练','quiet',`data-id="${esc(s.plan_snapshot.copy_source.session_id)}"`)}<p class="helper">上次的实际 RIR 不带入今天；完成前不计入实际训练量。</p>${s.plan_snapshot.copy_source.relation_adjustments?.length?`<p class="helper">${s.plan_snapshot.copy_source.relation_adjustments.length} 条前序组引用已不在当前安排中，未带入副本；其余可见组间安排保留。</p>`:''}</div>`:''}${detail?resultSummary(s,list,all):''}${list.length?(detail?`<details class="old-review"><summary>开练时记录与回顾</summary>${reviewSummary()}</details>`:reviewSummary()):''}${detail&&!s.deleted_at?button('copy-session',`${I('copy')}复制到今天`,'quiet full spaced',pending?'disabled':''):''}<div class="workout-summary"><span>${detail?'训练记录':'逐组记录本次实际'}</span><span>RIR 可留空，0 表示无剩余次数</span></div>${list.length?list.map(inst=>exerciseCard(inst,detail)).join(''):`<div class="empty">${I('dumbbell').replace('<svg','<svg class="empty-icon"')}<h3>准备好，开始第一组</h3><p>先添加今天想练的动作。新动作会准备一个空白草稿组。</p></div>`}${[['训练备注',sessionNotes(s)],['结束反馈',endFeedback(s)]].filter(([,text])=>text).map(([label,text])=>`<div class="form-panel spaced"><h3>${label}</h3><p class="helper">${esc(text)}</p></div>`).join('')}`,footer:detail?`${button('home',`${I('calendar')}返回月历`,'secondary grow')}${button('session-more',I('more')+' 更多','quiet')}`:`${button('open-catalog',`${I('plus')}添加动作`,'primary','id="add-exercises-entry" data-testid="add-exercises"')}${button('notes',I('note')+'<span>训练备注</span>','icon-label')}${button('workout-more',I('more')+'<span>更多</span>','icon-label')}`,testid:detail?'training-detail':'training-workbench'};
  }
  const freeSides={unknown:'尚未确认',both:'双侧',left:'左侧',right:'右侧',alternating:'交替'};
  function planScope(side,equipment,kind) {
    const label=side&&side!=='unknown'?freeSides[side]:null;
    return (label||'侧别待确认')+' · '+(equipment||(kind?kind+'（具体器械待确认）':'器械待确认'));
  }
  const freeCounts={unknown:'尚未确认',simultaneous:'一次计一次',per_limb:'每侧分别计数',alternating_total:'交替合计',not_applicable:'不按次数记录'};
  const freeFields={load_basis:'重量口径',equipment_instance_id:'本次器械',new_equipment:'新器械名称',side:'侧别',repetition_semantics:'次数含义',rom_protocol:'动作幅度',description:'动作设置'};
  function freeSource(inst){
    const sources=inst.free_recording.sources;
    return sources.length===1?sources[0]:sources.find(s=>s.rows[0].set_uuid===ui.freeSources?.[inst.id]);
  }
  function freeQuestion(row){
    const load=val(row,'load_value'),unit=val(row,'load_unit');
    return load&&unit?`${load} ${({stack_level:'档',level:'刻度'})[unit]||unit} 指什么？`:'重量指什么？';
  }
  function freeInputs(inst,form){
    const facts=inst.free_recording,attrs=`data-id="${esc(inst.id)}"`;
    function control(field,choices,hint){
      const attr=`data-condition="${field}" ${attrs}`,value=form.values[field]||'';
      const body=choices?`<select ${attr}>${Object.entries(choices).map(([key,text])=>`<option value="${esc(key)}" ${key===value?'selected':''}>${esc(text)}</option>`).join('')}</select>`:
        `<input type="text" ${attr} value="${esc(value)}" placeholder="${esc(hint)}">`;
      return `<label>${freeFields[field]}${body}</label>`;
    }
    const basis=Object.fromEntries(facts.basis.map(k=>[k,loadBasisLabels[k]||'不确定']));
    const modified=Object.keys(form.values).filter(k=>form.initial[k]!==form.values[k]);
    return `<div class="form-panel" data-testid="condition-form-${esc(inst.id)}">
      <strong>从本次起记录</strong><p class="helper">只填确定的条件，之前的实绩不变。器械同名时请核对编号。</p>
      ${control('load_basis',basis)}
      ${control('equipment_instance_id',{'':'未确认',...facts.equipment,'create':'添加新器械'})}
      ${form.values.equipment_instance_id==='create'?control('new_equipment',null,'例如 2 号架的杠铃'):''}
      ${control('side',freeSides)}${control('repetition_semantics',freeCounts)}
      ${control('rom_protocol',null,'例如 触胸至伸直')}
      ${control('description',null,'例如 平凳、中握距，未知留空')}
      <p class="helper" data-differences>本次调整 ${modified.map(k=>freeFields[k]).join('、')||'尚无'}</p>
      ${button('free-submit','确认本次条件','primary',attrs)}
      ${button('free-close','返回填写实绩','quiet',attrs)}
    </div>`;
  }
  function freeDifferences(inst,previous){
    if(!previous)return '';
    const before=previous.editable,current=inst.condition;
    const names={equipment_instance_id:'器械',side:'侧别',load_basis:'重量口径',
      repetition_semantics:'次数含义',rom_protocol:'动作幅度',settings:'动作设置'};
    const known=value=>value!=null&&value!==''&&value!=='unknown';
    const changed=Object.keys(names).filter(k=>known(before[k])&&known(current[k])&&
      JSON.stringify(before[k])!==JSON.stringify(current[k]));
    if(!changed.length)return '';
    const labels=changed.map(k=>k==='equipment_instance_id'?
      '器械从 '+(previous.equipment||'上次器械')+' 换成 '+(inst.free_recording.equipment[current[k]]||'本次器械'):names[k]+'有变化');
    return '<p class="helper">'+esc(labels.join('、'))+'。分开记录，不跨条件比较。</p>';
  }
  function freeRecording(inst){
    const facts=inst.free_recording,row=sets(inst)[0];if(!facts||!row)return '';
    const selected=freeSource(inst),latest=selected||facts.sources[0],form=ui.freeForms?.[inst.id];
    const attrs=`data-id="${esc(inst.id)}"`;
    const ref=e=>[date(e.at,true),e.position==null?'':'第 '+(e.position+1)+' 项',e.equipment||'器械待确认',freeSides[e.editable.side]||'侧别待确认',loadBasisLabels[e.editable.load_basis]||'重量口径待确认'].filter(Boolean).join(' · ');
    const history=latest?`<div class="free-last" data-testid="last-free-record">
      <strong>${selected&&latest!==facts.sources[0]?'所选实记':'上次实记'}</strong> · ${esc(ref(latest))}
      ${latest.rows.map(r=>`<p data-source-set="${esc(r.set_uuid)}">第 ${esc(r.set_number)} 组 · ${observation(r)}
        ${r.completion_state==='aborted'?' · 中止':''}${r.pain_flag||r.stop_reason==='pain'?' · 有不适':''}
        ${r.quality_status==='technique_limited'||r.stop_reason==='technical_limit'?' · 技术受限':''}</p>`).join('')}
      ${latest.missing.length?`<p class="helper">上次未确认 ${esc(latest.missing.join('、'))}。暂不比较。</p>`:''}
      ${facts.sources.length>1?`<label>选择哪次的条件<select data-free-source="${esc(inst.id)}">
        <option value="">请核对器械、时间和侧别</option>
        ${facts.sources.map(s=>`<option value="${esc(s.rows[0].set_uuid)}" ${s===selected?'selected':''}>${esc(ref(s))}</option>`).join('')}
      </select></label>`:''}
    </div>`:'<p class="helper">暂无上次实记。</p>';
    const missing=facts.missing.length?`<p class="helper">本次待确认 ${esc(facts.missing.join('、'))}。可直接记录实际。</p>`:
      `<p class="helper">本次已确认 ${esc([facts.equipment[inst.condition.equipment_instance_id],loadBasisLabels[inst.condition.load_basis],freeSides[inst.condition.side]].filter(Boolean).join(' · '))}</p>`;
    const changes=freeDifferences(inst,latest);
    if(facts.already_recorded)return `<details class="free-record"><summary>本次条件与上次实记</summary>${history}${missing}${changes}<p class="helper">已有实绩，变更条件请在动作设置中替换动作。</p></details>`;
    const actions=selected?.reusable?
      `${button('free-reuse',selected===facts.sources[0]?'沿用上次条件':'沿用所选条件','secondary',attrs)}${button('free-change','有变化','quiet',attrs)}`:
      button('free-open','补充条件','quiet',attrs);
    return `<div class="free-record" data-testid="free-record-${esc(inst.id)}">
      ${history}${missing}${changes}
      ${form?freeInputs(inst,form):
        `<div class="free-controls">
          ${button('free-open',esc(freeQuestion(row)),'quiet',`${attrs} data-control="weight" data-question="${esc(row.set_uuid)}"`)}
          ${actions}${button('free-unsure','暂不确定','quiet',attrs)}
        </div>`}
    </div>`;
  }
  function freeAction(action,id){
    const inst=instance(id);if(!inst?.free_recording||pending)return;
    ui.freeForms??={};
    const source=freeSource(inst);
    if(action==='free-close'||action==='free-unsure'){
      delete ui.freeForms[id];
      if(action==='free-unsure')notice={kind:'ok',text:'本次已填内容不变，未确认的条件留空。'};
      ui.focusSet=sets(inst)[0]?.set_uuid;render();return;
    }
    if(action==='free-open'||action==='free-change'){
      const useSource=action==='free-change',c=useSource?source.editable:inst.condition;
      const initial={load_basis:c.load_basis||'unknown',equipment_instance_id:c.equipment_instance_id||'',
        new_equipment:'',side:c.side||'unknown',repetition_semantics:c.repetition_semantics||'unknown',
        rom_protocol:c.rom_protocol||'',description:c.settings?.description||''};
      ui.freeForms[id]={initial,values:{...initial},useSource,baseRevision:inst.revision,
        versions:Object.fromEntries(sets(inst).map(r=>[r.set_uuid,r.revision])),
        original:useSource?source.rows[0]:null};
      persist();render();
      app.querySelector('[data-condition="load_basis"][data-id="'+CSS.escape(id)+'"]')?.focus();
      return;
    }
    const reuse=action==='free-reuse',form=ui.freeForms[id],changes={};
    if(!reuse){
      if(!form)return;
      for(const [key,value] of Object.entries(form.values))if(value!==form.initial[key])changes[key]=value;
      if(changes.equipment_instance_id==='create'){
        if(!changes.new_equipment?.trim()){notice={kind:'error',text:'请填写新器械名称。'};render();return}
        delete changes.equipment_instance_id;
      }else delete changes.new_equipment;
    }
    const original=reuse?source?.rows[0]:form.original;
    begin('record_conditions',{mode:reuse?'reuse':'edit',instance_id:id,base_revision:form?.baseRevision??inst.revision,
      set_revisions:form?.versions??Object.fromEntries(sets(inst).map(r=>[r.set_uuid,r.revision])),
      ...(original?{source:original.set_uuid,source_revision:original.revision}:{}),changes});
  }
  function conditionReceipt(payload,data){
    const inst=instance(payload.instance_id);
    if(!inst)return;
    for(const row of sets(inst)){
      const local=ui.drafts[identity(row)],version=payload.set_revisions[row.set_uuid];
      const saved=data?.sets?.find(r=>r.set_uuid===row.set_uuid);
      if(local?.base_revision===version&&row.revision===version+1&&saved?.revision===row.revision&&!local.review){
        local.base_revision=row.revision;rememberDraft(row,local);
      }
    }
    if(ui.freeForms)delete ui.freeForms[inst.id];
    ui.focusSet=sets(inst).find(r=>draft(r).dirty)?.set_uuid||sets(inst)[0]?.set_uuid;
    notice={kind:'ok',text:'已记录本次条件。实绩仍由你填写，过去的记录不变。'};
  }
  function exerciseCard(inst,detail){const rows=sets(inst),done=countComplete(inst),withPlan=rows.length&&rows.every(planned),open=!ui.collapsed?.[inst.id];const basis=inst.load_label||inst.condition?.load_label||({external_total_kg:'外部总重',plates_per_side_kg:'单边配重',per_dumbbell_kg:'每只哑铃',dumbbells_total_kg:'哑铃合计',single_implement_kg:'单件器械',machine_setting:'器械刻度',bodyweight_no_external:'自重',added_load_kg:'额外负重',assistance_setting:'助力大小',band_configuration:'弹力带设置'}[inst.condition?.load_basis]||'口径待确认');
    return `<article class="exercise-card ${open?'expanded':''}" data-testid="exercise-card-${esc(inst.id)}" id="exercise-card-${esc(inst.id)}"><div class="exercise-header"><button class="card-toggle" data-action="toggle-card" data-id="${esc(inst.id)}" aria-expanded="${open}" aria-label="${esc(itemTitle(inst))}，已记${done}组${withPlan?'，共'+rows.length+'组':''}">${thumbnail(inst)}<span class="grow"><span class="exercise-name">${esc(itemTitle(inst))}</span><span class="exercise-caption">${inst.planned?.muscle_target_ids?.length?`<span>动作目标 · ${esc(inst.planned.muscle_target_ids.map(key=>snap.target_choices?.[key]||key).join('、'))}</span>`:''}<span>${esc(inst.equipment_label||'器械待确认')} · ${esc(basis)}</span><span>${withPlan?done+' / '+rows.length+' 组完成':'已记 '+done+' 组'}</span>${rows.some(r=>r.completion_state==='skipped')?`<span>${rows.filter(r=>r.completion_state==='skipped').length} 组跳过</span>`:''}${rows.some(r=>r.set_type==='warmup')?`<span>${rows.filter(r=>r.set_type==='warmup').length} 组热身</span>`:''}</span>${attribution(inst)}<span class="progress-dots">${rows.map(r=>`<i class="progress-dot ${esc(r.completion_state)}" title="${stateNames[r.completion_state]||'未知'}"></i>`).join('')}</span></span></button>${button('instance-more',I('more'),'icon',`data-id="${esc(inst.id)}" aria-label="${esc(itemTitle(inst))}设置"`)}</div>${open?`<div class="card-body" data-testid="expanded-exercise">${inst.free_recording?'':reviewCard(inst,rows,basis)}${inst.mapping_targets?.length?`<p class="helper" data-testid="exercise-anatomy-mapping">已采用审核映射 · ${esc(inst.mapping_targets.map(item=>item.label+"（版本 "+item.version+"）").join("、"))}</p>`:""}${detail?'':freeRecording(inst)}<div class="measurement-caption">本次实际 · ${esc(basis)}${!inst.catalog_active?' · 目录已停用，保留历史定义':''}</div><div class="sets-header"><span>组</span><span>${loadLabel(inst)}</span><span>${measureLabel(inst)}</span><span>RIR</span></div>${rows.map(r=>setRow(r,inst,detail)).join('')||'<p class="helper">还没有组记录。</p>'}${!detail?button('add-set',`${I('plus')}添加组`,'add-row',`data-id="${esc(inst.id)}"`):''}${inst.free_recording?`<details class="free-record"><summary>查看本场安排与回顾依据</summary>${reviewCard(inst,rows,basis)}</details>`:''}<div class="card-actions">${button('progress','动作进展','quiet',`data-id="${esc(inst.catalog_id)}"`)}${button('history',`${I('history')}动作历史`,'quiet',`data-id="${esc(inst.id)}"`)}${inst.media?.length?button('media-details','媒体与许可信息','quiet',`data-id="${esc(inst.catalog_id)}"`):''}${!detail?(reviewAction(inst.id)?.recent_reading?'':button('advice','查看可选建议','quiet',`data-id="${esc(inst.id)}"`)):button('comparison','历史建议与实际','quiet',`data-id="${esc(inst.id)}"`)}${!detail&&rows.length?button('copy-last','沿用上一组为草稿','quiet',`data-id="${esc(inst.id)}"`):''}</div>${!detail?`<div class="exercise-order">${button('move-up','上移','quiet',`data-id="${esc(inst.id)}" ${instances()[0]?.id===inst.id?'disabled':''}`)}${button('move-down','下移','quiet',`data-id="${esc(inst.id)}" ${instances().at(-1)?.id===inst.id?'disabled':''}`)}</div>`:''}</div>`:''}</article>`;
  }
  const setTypes = {work:'工作组', warmup:'热身组', assessment:'测试组', other:'其他组'};
  const stopReasons = {unknown:'未记录', plan_target:'达到目标', target_rir:'达到目标余力',
    technical_limit:'技术终止', volitional_failure:'力竭', fatigue:'疲劳', pain:'疼痛或不适', other:'其他'};
  function setContextOption(row, field, label, options, disabled) {
    const selected = val(row, field) || (field === 'set_type' ? 'work' : 'unknown');
    const choices = Object.entries(options).map(([key, text]) =>
      `<option value="${key}" ${key === selected ? 'selected' : ''}>${text}</option>`).join('');
    return `<label>${label}<select aria-label="${label}" data-set="${esc(row.set_uuid)}"
      data-field="${field}" ${disabled ? 'disabled' : ''}>${choices}</select></label>`;
  }
  function relationLine(row){
    if(!row.relation_kind||!row.relation_group_id)return '';
    const kind=row.relation_kind,groups=[...new Set(instances().flatMap(sets).filter(r=>r.relation_kind===kind).map(r=>r.relation_group_id))],number=groups.indexOf(row.relation_group_id)+1;
    const parent=rowById(row.parent_set_uuid),parentInst=parent?instance(parent.session_exercise_id):null;
    const previous=parent&&parentInst?` · 接 ${displayName(parentInst)} 第 ${sets(parentInst).indexOf(parent)+1} 组`:row.parent_set_uuid?' · 前序组已删除':'';
    return `<div class="plan-line set-relation" data-relation-kind="${esc(kind)}" data-relation-group="${esc(row.relation_group_id)}" data-parent-set="${esc(row.parent_set_uuid||'')}">${row.completion_state==='draft'?'本次安排':'组间记录'}：${kind==='drop'?'递减组':'超级组'} ${number}${esc(previous)}</div>`;
  }
  function recordBasis(inst,row,compact=false) {
    const view=reviewState(),action=reviewAction(inst.id);
    const work=roleOf(row)==='work';
    const context=work?view.set_context?.[row.set_uuid]:null;
    const aligned=context&&context.position===roleNumber(inst,row);
    const prev=aligned&&context.previous;
    const actual=aligned&&context.last_actual;
    const merged=actual&&prev&&actual.set_uuid===prev.set_uuid&&actual.revision===prev.revision;
    const reference=(title,source)=>{
      if(!source)return '';
      const scope=[source.equipment||'器械待确认',freeSides[source.side],loadBasisLabels[source.load_basis]];
      return `<div class="record-last" data-source-set="${esc(source.set_uuid)}" data-revision="${esc(source.revision)}">
        <span>${title} · ${date(source.ended_at||source.started_at)}</span>
        <span>${observation(source)}</span>
        <small>${esc(scope.filter(Boolean).join(' · '))}${source.rest_recorded_s!=null?' · 组前实休 '+esc(source.rest_recorded_s)+' 秒':''}</small></div>`;
    };
    const prior=reference(merged?'上次实记（最近可比）':'上次实记',actual)
      +(aligned&&context.difference?`<div>${esc(context.difference)}</div>`:'')
      +(merged?'':reference('最近可比',prev));
    const target=targetText(row.planned||{});
    const limits=action?.local_applicability;
    const alert=[...(limits?.limitations||[]),...(limits?.pending||[])].join('。');
    const reason=!work?'仅记录'+(setTypes[roleOf(row)]||'本组')+'，不套用工作组实绩。':
      aligned?context.reason:context?'组位已变化，核对本组类型。':
      view.status==='stale'?'条件已更新，请先刷新回顾。':!action?
        (view.status==='locked_without_review'?'本场没有可用的开练时回顾。':'正在核对上次记录，可先填写。'):
        action.history?.status==='no_history'?'还没有上次记录。':'上次原组条件待核对。';
    return `${prior}
       ${target?`<div>本组计划：${esc(target)}</div>`:''}
       ${reason?`<div>${esc(reason)}</div>`:''}
       ${alert?`<div class="warning-line">${esc(alert)}</div>`:
         aligned&&context.watch?`<div class="record-watch">重点核对 · ${esc(context.watch)}</div>`:''}
       ${compact?'<small>填写本次实际值和组前实际休息，未填项保留空白。</small>':''}`;
  }
  function recordContext(inst,row) {
    if(!recordable(inst,row))return '';
    const unit=val(row,'load_unit');
    const basis=inst.load_label||inst.condition?.load_label||loadBasisLabels[inst.condition?.load_basis]||'口径待确认';
    const equipment=repeatedItem(inst)&&(inst.equipment_instance_label||inst.condition?.equipment_instance_id);
    const actual=unit?({level:'刻度',stack_level:'配重刻度'}[unit]||unit):'实际单位待确认';
    return `<div class="record-context" id="record-context-${esc(row.set_uuid)}">
      <strong>${esc(displayName(inst))}</strong> <span>${esc(itemPosition(inst))}</span> <span>${esc(setLabel(inst,row,true))}</span>
      <div>${equipment?`<span>${esc(equipment)}</span>`:''}<span>${esc(basis)}</span> <span>${esc(actual)}</span></div>
      ${recordBasis(inst,row)}
    </div>`;
  }
  function startControl(row,inst,rowName,detail){
    if(detail||!recordable(inst,row)||!activeSession(current()))return '';
    const running=row.completion_state==='in_progress'&&row.started_at;
    if(ui.setConflicts?.[row.set_uuid]||ui.drafts[identity(row)]?.conflictId)return '';
    if(!running&&(row.completion_state!=='draft'||row.started_at))return '';
    const title=running?'撤销开始':'开始本组';
    return `<div class="set-start">
      ${button(running?'cancel-set-start':'start-set',I(running?'undo':'play')+title,'secondary',
        `data-id="${esc(row.set_uuid)}" data-instance="${esc(inst.id)}" aria-label="${title} · ${esc(itemTitle(inst)+rowName)}" ${pending?'disabled':''}`)}
      <small>${running?esc(date(row.started_at,true))+' 开始':'可选，也可直接完成'}</small>
    </div>`;
  }
  function conflictChoices(row,local) {
    const id=row.set_uuid,reviewed=ui.conflictReview?.[id];
    const error=ui.setConflicts?.[id]||(ui.lastError?.set_id===id?ui.lastError:null);
    const attrs=`data-id="${esc(id)}" ${pending?'disabled':''}`;
    if(!error&&!reviewed&&staleDraft(row,local))return `<div class="conflict-panel">
      <strong>本地输入尚未保存，请核对当前版本</strong>
      <p>已保存（版本 ${esc(row.revision)}）：${observation(row)}</p>
      <p>本地输入（原版本 ${esc(local.base_revision)}）：${observation({...row,...local.values})}</p>
      ${button('review-local','已核对，保留输入继续编辑','secondary full tight',attrs+` data-revision="${esc(row.revision)}" data-edit="${esc(local.edit)}"`)}
      ${button('discard-local','放弃这份输入，保留已存版本','quiet',attrs+` data-edit="${esc(local.edit)}"`)}</div>`;
    if(!reviewed)return error?`<div class="row-error" role="alert">${esc(error.message)}
      ${error.conflicted?button('review-conflict','核对最新记录','secondary full tight',attrs):''}</div>`:'';
    const summary=r=>observation(r)+' · '+(stateNames[r.completion_state]||'状态待核对')+
      (r.rest_recorded_s!=null?' · 组前实休 '+esc(r.rest_recorded_s)+' 秒':'');
    return `<div class="conflict-panel"><strong>保存前，请核对两个版本</strong>
      <p>最新已保存：${summary(reviewed.server)}</p>
      <p>本地待保存：${summary({...reviewed.server,...local.values})}</p>
      <p class="helper">选本地输入后，还需点击保存。未改字段保留最新内容。</p>
      ${button('keep-current','保留已保存版本，放弃本地输入','secondary full tight',attrs)}
      ${button('rebase-draft','保留本地输入，继续核对','secondary full tight',attrs)}</div>`;
  }
  function setRow(row,inst,detail){const d=draft(row),completed=row.completion_state==='completed',editing=ui.editing[row.set_uuid],readOnly=(completed||detail)&&!editing,field=measureField(inst);
    const context=detail?'':recordContext(inst,row);
    const ordinal=roleNumber(inst,row),type=roleOf(row);
    const rowName=type==='work'?'第'+ordinal+'组':(setTypes[type]||'组')+ordinal;
    const input=(f,label,type='decimal')=>`<label><span class="field-label">${label}</span><input type="text" inputmode="${type}" autocomplete="off" data-set="${esc(row.set_uuid)}" data-field="${f}" value="${esc(val(row,f))}" aria-label="${label}${esc(rowName)}" ${context?`aria-describedby="record-context-${esc(row.set_uuid)}"`:''} placeholder="—" ${readOnly?'readonly':''}></label>`;
    const planned=row.planned||{},pqty=targetQuantity(planned);
    const unit=val(row,'load_unit');
    return `<div class="set-block ${completed?'completed':''}" id="set-row-${esc(row.set_uuid)}" data-testid="set-row-${esc(row.set_uuid)}" data-set-id="${esc(row.set_uuid)}">${context}<div class="set-main"><span class="set-number ${type==='warmup'?'warmup':''}" title="${setTypes[type] || '组类型未知'}">${type==='warmup'?'热':ordinal}</span>${input('load_value',loadLabel(inst))}${input(field,measureLabel(inst),field==='reps'?'numeric':'decimal')}${input('rir','RIR')}</div>
      ${readOnly?(row.rest_recorded_s==null?'':`<p class="helper">实记休息 ${esc(row.rest_recorded_s)} 秒 · ${esc(row.rest_recorded_method||'方式未填')}</p>`):
        `<div class="actual-rest"><label>组前实际休息（秒，可不填）<input type="text" data-set="${esc(row.set_uuid)}"
          data-field="rest_recorded_s" inputmode="decimal" value="${esc(val(row,'rest_recorded_s'))}" autocomplete="off"
          placeholder="手记" aria-label="手记组前实际休息秒数${esc(rowName)}"></label></div>`}
      <div class="set-subline"><div class="row"><select data-set="${esc(row.set_uuid)}" data-field="load_unit" aria-label="重量单位${esc(rowName)}" ${readOnly?'disabled':''}><option value="">选单位</option>${['kg','lb','level','stack_level'].map(u=>`<option value="${u}" ${unit===u?'selected':''}>${({level:'刻度',stack_level:'配重刻度'})[u]||u}</option>`).join('')}</select><span class="set-state ${d.dirty?'dirty':''}" data-draft-state="${esc(row.set_uuid)}">${d.dirty?(storageError?'未能保存在本机':staleDraft(row,d)?'输入待核对':'仅存于本机，待同步'):completed?'✓ 已完成':row.completion_state==='draft'?'已存草稿':stateNames[row.completion_state]||'未知'}</span></div>${button('set-menu',I('more')+' 更多','set-menu-button',`data-id="${esc(row.set_uuid)}" aria-label="${esc(rowName)}更多"`)}</div>
      ${row.conflicted?'<p class="warning-line">此组有修订冲突。显示已保存的实绩，请在训练管理中核对。</p>':''}
      ${editing&&detail&&!completed?`<div class="form-panel"><label>本组实际结束时间（含时区）
        <input type="text" autocomplete="off" data-set="${esc(row.set_uuid)}" data-field="ended_at" value="${esc(val(row,'ended_at'))}"
          aria-label="本组实际结束时间" placeholder="年-月-日T时:分+08:00"></label>
        <p class="helper">请按真实执行时间填写。训练起止为 ${esc(current().started_at)} 至 ${esc(current().ended_at||'未结束')}。</p></div>`:''}
      ${startControl(row,inst,rowName,detail)}
      <button type="button" class="complete-button ${completed?'saved':''} ${editing?'correction':''}" data-action="${readOnly?'completed-noop':'complete-set'}" data-id="${esc(row.set_uuid)}" data-instance="${esc(inst.id)}" data-state-label="${readOnly?(completed?'已完成':'未完成草稿'):editing?'保存更正':'完成本组'}" aria-label="${readOnly?(completed?'已完成':'未完成草稿'):editing?'保存更正':'完成'}${esc(rowName)}" ${pending?.command.payload.set_id===row.set_uuid?'disabled':''}>${editing?'更正':I(completed||!detail?'check':'clock')}</button>
      ${(row.pain_flag===true||row.pain_flag===1)||row.quality_status==='technique_limited'?`<div class="warning-line">${(row.pain_flag===true||row.pain_flag===1)?'有不适记录 ':''}${row.quality_status==='technique_limited'?'动作技术受限':''}</div>`:''}${relationLine(row)}${!context&&(pqty||planned.load_value!=null)?`<div class="plan-line">本组计划：${planned.load_value!=null?esc(loadReading(planned.load_value,planned.load_unit))+' · ':''}${esc(pqty)}${planned.rir!=null?' · 目标 RIR '+esc(planned.rir):''}</div>`:''}${ui.menus[row.set_uuid]?`<div class="row-menu"><div class="set-context">${setContextOption(row,'set_type','组类型',setTypes,readOnly)}${setContextOption(row,'stop_reason','停止原因（可选）',stopReasons,readOnly)}</div>${(completed||detail)&&!editing?button('edit-completed','更正本组','secondary',`data-id="${esc(row.set_uuid)}"`):!completed?button('save-draft','保存草稿','secondary',`data-id="${esc(row.set_uuid)}" data-instance="${esc(inst.id)}"`):button('cancel-correction','取消更正','quiet',`data-id="${esc(row.set_uuid)}"`)}${button('set-details','组的详细记录 · 休息与时间','quiet',`data-id="${esc(row.set_uuid)}"`)}${!detail?button('copy-row','复制为新草稿','quiet',`data-id="${esc(row.set_uuid)}" data-instance="${esc(inst.id)}"`):''}${button('delete-set',I('trash')+' 删除','danger',`data-id="${esc(row.set_uuid)}"`)}</div>`:''}${conflictChoices(row,d)}</div>`;
  }
  function catalogResults(){
    const raw=snap.catalog||{};
    if(Array.isArray(raw.search_index)){
      const query=ui.query.toLowerCase().replaceAll('ß','ss').replaceAll('ς','σ');
      const names=item=>item.search_terms||[String(item.name||'').toLowerCase()];
      const compare=(a,b)=>a<b?-1:a>b?1:0;
      let items=raw.search_index.filter(item=>(!query||names(item).join(' ').includes(query))&&(!ui.region||(item.regions||[]).includes(ui.region))&&(!ui.equipment||item.equipment_type===ui.equipment)&&(ui.catalogView!=='favorites'||item.favorite)&&(ui.catalogView!=='recent'||item.last_used_at)&&(ui.catalogView!=='custom'||item.custom));
      if(query){const score=item=>names(item).some(n=>n===query)?0:names(item).some(n=>n.startsWith(query))?1:2;items.sort((a,b)=>score(a)-score(b)||compare(a.name,b.name));}
      else if(ui.catalogView==='recent')items.sort((a,b)=>compare(b.last_used_at||'',a.last_used_at||'')||compare(b.name,a.name));
      const total=items.length,offset=Number(ui.offset||0),media=new Map((raw.items||[]).map(item=>[item.exercise_id,item]));
      items=items.slice(offset,offset+30).map(item=>({...item,thumbnail:media.get(item.exercise_id)?.thumbnail,media:media.get(item.exercise_id)?.media||[]}));
      return {items,total,offset,limit:30,query:ui.query};
    }
    const filters=raw.filters||{},matches=(raw.query||'')===ui.query&&(filters.regions?.[0]||'')===ui.region&&(filters.equipment_type||'')===ui.equipment&&(filters.view||'all')===ui.catalogView;
    return matches?raw:{};
  }
  function targetChoice(){
    return `<label class="picker-target">下一个动作的训练目标（可选）
      <select data-local="catalogTarget" aria-label="下一个动作的训练目标">
        <option value="">不另指定 · 按原计划或动作查看</option>
        ${Object.entries(snap.target_choices||{}).map(([id,name])=>
          `<option value="${esc(id)}" ${ui.catalogTarget===id?'selected':''}>${esc(name)}</option>`).join('')}
      </select></label>`;
  }
  function catalog(){const cat=catalogResults(),items=cat.items||[];return {top:`${back('close-catalog')}<div class="title"><h1>添加动作</h1><div class="caption">选中后返回训练页，填写重量、次数和 RIR</div></div>${button('close-catalog',I('close'),'icon','aria-label="关闭动作选择"')}`,filters:`<div class="search-box">${I('search')}<input data-search="catalog" id="catalog-search" data-testid="catalog-search" aria-label="搜索动作" value="${esc(ui.query)}" placeholder="搜索名称、英文或别名" autocomplete="off"></div><div class="region-scroll">${button('catalog-region','全部部位','chip '+(!ui.region?'active':''),'data-id=""')}${(snap.regions||[]).map(r=>button('catalog-region',r.name,'chip '+(ui.region===r.id?'active':''),`data-id="${esc(r.id)}"`)).join('')}</div><div class="filter-line"><div class="chips">${[['recent','最近'],['favorites','收藏'],['all','全部']].map(([key,title])=>button('catalog-view',title,'chip '+(ui.catalogView===key?'active':''),`data-id="${key}"`)).join('')}</div><select data-catalog-equipment aria-label="器械筛选"><option value="">全部器械</option>${(snap.equipment_types||[]).map(e=>`<option value="${esc(e.id)}" ${e.id===ui.equipment?'selected':''}>${esc(e.name)}</option>`).join('')}</select></div>`,body:`${targetChoice()}<div class="result-count">${cat.total??items.length} 个匹配动作${cat.total>items.length?` · 当前 ${Number(cat.offset||0)+1}–${Number(cat.offset||0)+items.length}`:''}</div><div class="catalog-list" data-catalog-query="${esc(cat.query??'')}">${items.map(item=>catalogCard(item)).join('')}</div>${!items.length?(pending?.command.action==='catalog'?'<div class="skeleton" role="status" aria-label="正在搜索动作"></div>':`<div class="empty"><h3>没有找到匹配动作</h3><p>试试别名、英文名称，或清除筛选。</p>${button('catalog-clear','清除筛选','secondary')}</div>`):''}${cat.total>(cat.limit||30)?`<div class="row between spaced">${button('catalog-prev','上一页','secondary',`${Number(cat.offset||0)===0?'disabled':''}`)}<small>${Math.floor(Number(cat.offset||0)/(cat.limit||30))+1} / ${Math.ceil(cat.total/(cat.limit||30))}</small>${button('catalog-next','下一页','secondary',`${Number(cat.offset||0)+(cat.limit||30)>=cat.total?'disabled':''}`)}</div>`:''}`,testid:'exercise-catalog'};}
  function catalogCard(item){const id=item.exercise_id||item.id,existing=instances().find(x=>x.catalog_id===id);return `<article class="catalog-card" data-testid="catalog-item-${esc(id)}"><div class="row">${thumbnail(item)}<div class="grow"><h3 class="exercise-name">${esc(item.name||item.name_zh)}</h3><div class="exercise-caption">${esc(item.equipment_label||item.equipment_type||'器械未注明')}</div>${existing?'<small>本场已存在此动作</small>':''}</div></div>${attribution(item)}<div class="catalog-controls">${button('catalog-info',I('info'),'icon',`data-id="${esc(id)}" aria-label="${esc(item.name)}详情"`)}${existing?button('catalog-existing','回到已有动作','secondary',`data-id="${esc(existing.id)}"`):''}${button('catalog-select',existing?`${I('plus')}再次添加此动作`:`${I('plus')}添加`,'select-exercise',`data-id="${esc(id)}" ${pending?'disabled':''}`)}</div>${ui.catalogDetail===id?`<div class="catalog-detail"><p>${esc(item.description||item.description_zh||'动作条件将在添加后设置；目录默认口径不代表你已经确认。')}</p><p>${({duration:'记录时长（秒）',distance:'记录距离（米）',repetitions:'记录次数'})[item.recording_mode]||'记录方式未定义'} · ${esc(item.load_label||'口径待确认')}</p>${button('favorite',item.favorite?'取消收藏':'收藏动作','quiet',`data-id="${esc(id)}"`)}${button('catalog-detail-legacy','完整详情与媒体来源','quiet',`data-id="${esc(id)}"`)}</div>`:''}</article>`;}
  function earlierHistory(result){
    const older=[...(result.older_sessions||[])].reverse();
    if(!older.length)return '<p class="helper spaced">尚无上上次同动作训练的可排序记录。</p>';
    const previous=older.find(item=>(item.records||[]).some(r=>r.daily_comparability?.comparable===true));
    const card=(item,label)=>`<div class="form-panel spaced previous-history-card" data-session-id="${esc(item.session_id)}"><h3>${label} · ${date(item.occurred_at)}</h3><p class="helper">${stateNames[item.status]||'状态未知'} · 场次 ${esc(item.session_id)}</p>${(item.records||[]).map((record,index)=>{const row=record.observation||record;return `<p class="tight">第 ${esc(row.set_number??index+1)} 组 · ${observation(row)}</p><p class="helper">${row.daily_comparability?.comparable===true?'动作与器械条件相符；负荷、原组位及努力程度需分别核对':'可比条件不足，保留原值'} · ${stateNames[row.completion_state]||'状态未知'}</p>`;}).join('')}</div>`;
    return `${previous?card(previous,'更早一次条件相符的训练'):'<p class="helper spaced">更早的记录尚无已确认相符的动作与器械条件。</p>'}<details class="form-panel spaced"><summary>更早的全部同动作场次（${older.length} 场）</summary>${older.map(item=>card(item,'实际训练')).join('')}</details>`;
  }
  function bodyReading(result){
    const cards=result.body_reading||[];
    if(!cards.length)return '';
    const pain={reported:'有',denied:'明确没有',unknown:'不确定'};
    const reasons={unknown_protocol:'设备或测量协议未完整记录，无法匹配本人基线。',
      insufficient_same_stream_days:'同来源、设备和协议的历史记录日不足，保留本次读数。',
      incomplete_episode:'仅确认存在主睡眠片段，完整主睡眠时长及基线不可用。',
      ambiguous_main_sleep:'有多个可能的主睡眠来源或记录，无法选择可比对象。',
      main_sleep_not_available:'此前 24 小时没有可核实的主睡眠记录。',
      metric_not_available:'截止时尚无此指标的可用记录。'};
    const baseline=(row,unit)=>!row?'':row.status!=='available'?`<p class="helper">${esc(row.status==='incomplete_episode'&&row.episode_complete===null?'完整性未知，无法用整晚主睡眠作比较。':reasons[row.status]||'本人基线不可用。')}</p>`:
      `<details class="tight" data-testid="review-body-baseline"><summary>本人同来源、设备和协议基线 · 中位数 ${esc(row.baseline_median)} ${esc(unit||'')}</summary>
        <p class="helper">${esc((row.protocol||[]).join(' · '))}</p>
        <p class="helper">有效记录日 ${esc(row.baseline_daily_n)}${row.baseline_window_days!=null?' / '+esc(row.baseline_window_days):''}
          · ${esc((row.baseline_dates||[]).join('、'))}</p>
        ${row.baseline_window||row.reference_window?`<p class="helper">观察范围 ${esc((row.baseline_window||row.reference_window).start)} 至 ${esc((row.baseline_window||row.reference_window).end)}</p>`:''}
        <p class="helper evidence-refs">基线原记录 ${esc((row.baseline_source_ids||[]).join('、'))}</p>
      </details>`;
    return `<section class="form-panel spaced" data-testid="advice-body-records"><h3>截止时可见的身体记录</h3>${cards.map(card=>`<div class="spaced"><strong>${esc(card.title)}</strong>
      ${card.observations.length?card.observations.map(p=>`<p class="tight">${esc(pain[p.value]??p.value)} ${esc(card.display_unit??card.unit??'')} ${p.at?' · '+(p.at.includes('T')?date(p.at,true):esc(p.at)):''}</p>
        <p class="helper">${esc(p.description||'')}</p>${baseline(p.baseline,card.display_unit??card.unit)}`).join(''):
        `<p class="helper">${esc(reasons[card.missing_reason]||'暂无可用读数。')}</p>`}
      <details><summary>原记录与范围</summary><p class="helper">${card.valid_n!=null?`有效/总数 ${esc(card.valid_n)}/${esc(card.total_n??'未知')} · `:''}${card.window?`${esc(card.window.start)} 至 ${esc(card.window.end)} · `:''}截止 ${esc(card.cutoff_time||'')}</p>
        ${card.observations.filter(p=>p.scale_version).map(p=>
          `<p class="helper">量表版本 ${esc(p.scale_version)} · 记录 ${esc(p.record_id)}</p>`).join('')}
        <p class="helper">${esc((card.source_record_ids||[]).join('、'))}</p></details></div>`).join('')}</section>`;
  }
  function copyPreview(r,inst){
    const review=ui.copyReview,offer=r.copy_proposal;
    if(!offer?.changes?.length||review?.source_set_id!==r.set_uuid||
       review.source_revision!==r.revision||review.instance_id!==inst?.id||review.base_revision!==inst.revision)return '';
    const basis=c=>[loadBasisLabels[c?.load_basis]||'口径待确认',freeSides[c?.side]].filter(Boolean).join(' · ');
    const draft=offer.actual;
    return `<div class="form-panel" data-testid="confirm-copy">
      <strong>${esc(offer.changes.join('、'))}有变化</strong>
      <p>上次 ${esc(basis(r.condition))} · ${observation(r)}</p>
      <p>本次 ${esc(basis(inst.condition))} · ${esc(setTypes[draft.set_type])} ·
        ${offer.converted?'按器具记录换算为 '+esc(loadReading(draft.load_value,draft.load_unit)):'重量留空，请核对并手填'}</p>
      ${button('confirm-copy','确认后生成草稿','secondary full',`data-id="${esc(r.set_uuid)}"`)}
      ${button('cancel-copy','取消复制','quiet full')}</div>`;
  }
  function history(){if(pending?.command.action==='history')return {top:`${back('history-back')}<h1>动作历史</h1>`,body:'<div class="loading">正在读取该动作的最近两次及更早训练记录…</div>'};const inst=instance(ui.historyInstance),raw=snap.history?.instance_id===ui.historyInstance?snap.history:{},result=raw.result||raw.history||raw,rows=result.records||[],latest=result.latest_session;return {top:`${back('history-back')}<div class="title"><h1>动作历史</h1><div class="caption">${esc(inst?displayName(inst):'最近一次真实训练')}</div></div>`,body:`<div class="readonly-note">上次实际仅作事实参考，不自动填入本次，也不代表今天的能力。</div>${latest?`<div class="history-card"><div class="row between"><h3>${date(latest.occurred_at||latest.started_at)}</h3><span class="badge">${stateNames[latest.session_status||latest.status]||'状态未知'}</span></div><p class="helper">该次训练的全部已记录组；记录完整性以实际采集为准。</p>${rows.map((record,i)=>{const r=record.observation||record;return `<div class="history-row"><span>${i+1}</span><div><div class="quantity">${observation(r)}</div><small>${esc(({external_total_kg:'外部总重',plates_per_side_kg:'单边配重',per_dumbbell_kg:'每只哑铃',machine_setting:'器械刻度',bodyweight_no_external:'自重',assistance_setting:'助力大小'})[r.load_basis||r.condition?.load_basis]||'口径待确认')} · ${stateNames[r.completion_state]||'状态未知'}${r.set_type==='warmup'?' · 热身组':''}${r.deleted_at?' · 已删除':''}${(r.pain_flag===true||r.pain_flag===1)?' · 有不适':''}${r.quality_status==='technique_limited'?' · 技术受限':''}</small></div>${!r.deleted_at&&activeSession(current())?button('copy-history',I('copy'),'icon',`data-id="${esc(r.set_uuid)}" aria-label="填入历史第${i+1}组为草稿"`):''}</div>${copyPreview(r,inst)}`;}).join('')}</div>`:`<div class="empty"><h3>${result.status==='no_history'?'首次记录':'暂无可排序的同动作历史'}</h3><p>${result.status==='no_history'?'暂无该动作的个人训练记录，可以自由记录第一组。':'可能有时间、可见性或条件未知的记录；请查看详细说明。'}</p></div>`}${rows.some(r=>r.daily_comparability?.comparable===false)?'<p class="helper spaced">部分条件与本次不完全可比。保留原值，不把不同口径换算成统一重量。</p>':''}${earlierHistory(result)}${(result.unranked_records||[]).length?`<div class="form-panel spaced"><h3>时间未知的实际记录</h3>${result.unranked_records.map(r=>`<p class="helper">${observation(r)}</p>`).join('')}</div>`:''}<p class="helper spaced">复制仅生成新草稿，不复制实际 RIR、疼痛、质量、时间或完成身份。</p>${button('history-details','历史与比较详情','secondary full spaced')}`};}
  function effortLabel(r){
    if(r.rir_interval||r.rir_qualifier==='at_least'){const low=r.rir_interval?.lower??r.rir,high=r.rir_interval?.upper??null;return `RIR ${low==null?'≤'+esc(high):high==null?'≥'+esc(low):low===high?esc(low):esc(low)+'–'+esc(high)}`;}
    if(r.rir!=null)return `RIR ${esc(r.rir)}`;
    if(r.rpe!=null||r.original_rpe!=null)return `RPE ${esc(r.rpe??r.original_rpe)} · ${esc(r.effort_scale||r.rpe_scale||'原协议未记录')}（未换算为 RIR）`;
    return 'RIR 未填';
  }
  function observation(r){const quantity=r.reps!=null?`${esc(r.reps)} 次`:r.duration_s!=null?`${esc(r.duration_s)} 秒`:r.distance_m!=null?`${esc(r.distance_m)} 米`:'测量未记录';return `${r.load_value!=null?`${esc(loadReading(r.load_value,r.load_unit))} × `:''}${quantity} · ${effortLabel(r)}`;}
  function comparisonReading(comparison) {
    if(!comparison)return '';
    const headings={definition_version:'动作定义版本',equipment_instance_id:'器械',load_basis:'负荷口径',
      side:'侧别',rom_protocol:'动作幅度',repetition_semantics:'计次方式',settings:'器械设置',
      measurement_mode:'测量方式',reference_protocol:'比较协议'};
    const label=(field,value)=>value==null?'未知':field==='load_basis'?(loadBasisLabels[value]||value):
      typeof value==='object'?JSON.stringify(value):String(value);
    return `<details class="tight review-evidence"><summary>${comparison.comparable?'核对比较条件':'查看条件差异'}</summary>
      <p class="helper">${comparison.comparable?'动作与器械条件相符。组位、负荷及努力程度仍需分别核对。':
        '此组用于回查实际记录，不作为量化比较。'}</p>
      ${(comparison.differences||[]).map(row=>`<p class="helper">${esc(headings[row.field]||row.field)} · 历史 ${esc(label(row.field,row.historical))}
        · 本次 ${esc(label(row.field,row.planned))}</p>`).join('')}
    </details>`;
  }
  function reviewHistory() {
    const inst=instance(ui.historyInstance),history=reviewAction(ui.historyInstance)?.history||{},latest=history.latest_session;
    const rows=history.records||[];
    return {top:`${back('history-back')}<div class="title"><h1>${esc(historyLabel(history))}</h1><div class="caption">${esc(inst?displayName(inst):'')}</div></div>`,
      body:latest?`<div class="history-card" data-testid="review-history-reference" data-history-session-id="${esc(latest.id??latest.session_id)}">
        <h3>${date(latest.occurred_at||latest.started_at)}</h3>
        <p class="helper">${historyLabel(history)} · 训练前回顾所引用的原组</p>
        ${rows.map((row,index)=>{const r=row.observation||row;return `<div class="history-row"
          data-history-set-id="${esc(r.set_uuid)}"><span>${esc(r.set_number??index+1)}</span>
          <div><div class="quantity">${observation(r)}</div><small>${date(r.ended_at||r.started_at||latest.occurred_at,true)}
            · ${esc(loadBasisLabels[r.load_basis||r.condition?.load_basis]||'口径待确认')}</small>
            ${comparisonReading(row.daily_comparability||r.daily_comparability)}</div></div>`;}).join('')}
      </div>${button('history-back','返回继续记录','primary full spaced')}`:
      `<div class="empty"><p>此版本暂无可回查的历史参考。</p>${button('history-back','返回继续记录','primary')}</div>`};
  }
  const loadBasisLabels={external_total_kg:'外部总重',plates_per_side_kg:'单边配重',per_dumbbell_kg:'每只哑铃',
    dumbbells_total_kg:'哑铃合计',single_implement_kg:'单件器械',machine_setting:'器械刻度',
    bodyweight_no_external:'自重',added_load_kg:'额外负重',assistance_setting:'助力大小',band_configuration:'弹力带设置'};
  const optionLabels={double_progression:'双进阶',heavier_lower_reps:'较高负荷、较低次数',repetition_progression:'原负荷增加次数'};
  function adviceRefusals(action) {
    const labels={session_outcome_unspecified:'训练目标尚未指定',session_outcome_ambiguous:'动作目标尚未分配',
      session_outcome_expired:'训练目标已超出有效期',no_comparable_completed_work_history:'暂无符合条件的已完成工作组',
      confirmed_equipment_steps_required:'缺少已确认的器械档位',local_knowledge_store_missing:'此工作区没有可用的已审核规则',
      knowledge_authority_unavailable:'暂时无法读取规则权限',latest_body_pain_report_requires_current_review:'已有不适记录需要核对',
      fatigue_requires_current_review:'已记录明显疲劳，先核对当天状态',fatigue_scale_unknown:'疲劳量表需核对',
      soreness_scope_or_scale_unknown:'酸痛程度或部位待确认',
      body_pain_scope_or_status_requires_clarification:'不适范围或状态待确认'};
    const optionReasons=(action?.groups||[]).flatMap(group=>(group.options||[]).flatMap(option=>
      option.metric?.candidate_applicability?.reason_codes||[]));
    const readings=[...new Set([...(action?.reason_codes||[]),...optionReasons])].map(key=>labels[key]).filter(Boolean);
    return readings.length?`<details class="review-evidence tight"><summary>查看本动作的适用条件</summary>
      ${readings.map(reason=>`<p class="helper">${esc(reason)}</p>`).join('')}</details>`:'';
  }
  function recentSets() {
    const action=reviewAction(ui.historyInstance),reading=action?.recent_reading;
    const today=reviewState().review?.today_reading;
    const observed=today?.later_observation?.instance_id===ui.historyInstance?today.later_observation:today;
    const position=String(observed?.instance_id)===String(ui.historyInstance)&&observed?.set_position||reading?.focus_position;
    const rows=[...(reading?.records||[])].reverse();
    const linked=new Set((observed?.records||[]).map(point=>point.id).filter(Boolean));
    const rank=p=>p.position!==position?2:linked.has(p.id||p.record_refs?.[0])?0:1;
    const records=position?rows.sort((a,b)=>rank(a)-rank(b)):rows;
    const unit={repetitions:'次',reps:'次',m:'米',s:'秒',distance:'米',duration:'秒'};
    return {top:`${back('history-back')}<div class="title"><h1>最近实绩</h1>
        <div class="caption">${esc(action?.exercise_name||'')} · 本场第 ${esc((action?.position??0)+1)} 个动作</div></div>`,
      body:`<section data-testid="recent-originals" data-instance-id="${esc(ui.historyInstance)}">
        ${reading?`<h2>${esc(reading.headline)}</h2><p class="tight">${esc(reading.brief)}</p>`:''}
        ${records.map(row=>`<article class="recent-set" data-source-id="${esc(row.record_refs?.[0])}"
            data-revision="${esc(row.revision)}">
          <h3>${row.occurred_at?date(row.occurred_at,true):esc(row.date)} · 原第 ${esc(row.position)} 个工作组</h3>
          <p>${row.recorded_load!=null?`${esc(loadReading(row.recorded_load,row.recorded_unit))} × `:''}${esc(row.value??'未记录')} ${esc(unit[row.unit]||row.unit)}
            · ${effortLabel(row)}${esc(recordedRest(row))}</p>
          ${row.ambiguous?'<p>记录同时发生，无法确定先后。</p>':!row.comparison_eligible?'<p>保留原始记录，严格对照条件不足。</p>':''}
          <p class="helper">${esc(loadBasisLabels[row.load_basis]||row.load_basis||'负荷口径待核对')}
            ${row.equipment_instance_id?' · 原器械 '+esc(row.equipment_instance_id):''}</p>
          <p class="helper">场次 ${esc(row.session_id)} · 原组修订 ${esc(row.revision)}</p>
          <p class="helper">原组 ${esc(row.record_refs?.join('、'))}</p>
        </article>`).join('')||'<p>当前没有可回查的签发记录。</p>'}
      </section>${button('history-back','返回继续记录','primary full spaced')}`};
  }
  function actionReading(action) {
    const reading=action?.recent_reading;
    if(!reading)return '';
    return `<section class="action-recent" data-testid="action-recent-${esc(action.instance_id)}">
      <strong>${esc(reading.headline)}</strong>
      ${reading.brief?`<p>${esc(reading.brief)}</p>`:''}
    </section>`;
  }
  function archivedAdvice(inst) {
    // A restored older workbench may still carry an action-specific receipt.
    // Read its frozen scope only, without requesting or adopting another option.
    const receipt=snap.advice,scope=receipt?.observation_scope;
    if(!inst||!scope||scope.selected_instance_id!==inst.id||receipt.instance_id!==inst.id||
       receipt.session_uuid&&receipt.session_uuid!==current()?.session_uuid)return '';
    const selected=scope.selected_instance_record_ids||[],session=scope.session_started_record_ids||[];
    const missing=scope.unassigned_same_action_record_ids||[];
    return `<details class="tight"><summary>旧版记录 · ${receipt.issuance_phase==='in_training_update'?'训练中更新':'练前核对'} · ${date(receipt.issued_at,true)}</summary>
      <p>${esc(receipt.issuance_context_text)}</p>
      <p data-selected-record-ids="${esc(selected.join(','))}" data-session-record-ids="${esc(session.join(','))}">
        当前这次动作${missing.length?'可确认':''}已开始 ${selected.length} 组。本场训练已开始 ${session.length} 组。
        ${missing.length?'另有 '+missing.length+' 条同动作记录缺少实例身份。':''}</p>
      ${bodyReading(receipt)}</details>`;
  }
  // A server receipt binds one inspected plan to its signed candidate.
  // The plan remains unchanged until a separate user confirmation.
  let checkedTrial=null;
  const checkedOption=(review,selector)=>review.review_id+'/'+selector.id;
  function optionChange(amount,unit) {
    if(amount==null)return '未指定负荷';
    if(!amount)return '负荷相同';
    return (amount<0?'下调 ':'上调 ')+loadReading(Number(Math.abs(amount).toPrecision(12)),unit);
  }
  function trialTarget(label,target,unit) {
    const value=targetText({...target,rir:null});
    return `<div><span>${esc(label)} · ${esc(unit)}</span><strong>${esc(value)}</strong>
      <span>计划余力 ${target.rir==null?'未指定':esc(target.rir)+' 次'}</span>
      ${target.rest_seconds==null?'':`<span>计划休息 ${esc(target.rest_seconds)} 秒</span>`}</div>`;
  }
  function advice() {
    const view=reviewState(),review=view.review,action=reviewAction(ui.historyInstance),inst=instance(ui.historyInstance);
    const {canRefresh,note,locked}=reviewStatus(view);
    const options=reviewOptions(action).filter(({row})=>!ui.optionSet||row.set_uuid===ui.optionSet);
    const plan=action?.original_plan||(inst?sets(inst):[]);
    return {top:`${back('history-back')}<div class="title"><h1>系统可选建议</h1>
        <div class="caption">${esc(action?.exercise_name||(inst?displayName(inst):''))}
          ${action?' · 本场第 '+esc(action.position+1)+' 个动作':''}</div></div>`,
      body:`${note?`<p role="status">${esc(note)}</p>`:''}
      <section class="form-panel advice-summary">
        ${!locked?trainingState(action?[action]:[]):''}
        ${restrictedHistory(action?.history,inst)}
        ${options.length?`<p>只改你确认的本组计划，实绩另填。</p>
          ${button('keep-plan','暂不采纳，保留原计划','secondary full tight')}`:actionReading(action)}
        ${!options.length&&plan.length?`<section class="tight"><h3>${locked?'开练时计划':'本次计划'}</h3>${planReading(plan)}</section>`:''}
        ${!options.length&&view.status==='ready'?`<p class="tight" data-testid="no-numeric-option">${esc(noCandidateReading(action?[action]:[],'当前没有获许可的数值选项。'))}</p>`:''}
        ${!options.length?reviewLinks(view,inst,action?.recent_reading?.focus_position):''}
        ${review?.cutoff_time?`<p class="helper">记录截止 · ${date(review.cutoff_time,true)}</p>`:''}
      </section>
      ${options.map(({group,row,groupIndex,option,optionIndex,selector})=>{
        const basis=option.basis,source=basis.source_observation||{};
        const unit=loadBasisLabels[action.condition?.load_basis]||'负荷口径待核对';
        const access=option.confirmation;
        const scope=planScope(action.condition?.side,inst?.equipment_instance_label,inst?.equipment_label);
        const sourceLabel='原第 '+access.source_position+' 个工作组';
        const checkPlan=access.status==='check_plan',mustCheck=checkPlan&&checkedTrial?.key!==checkedOption(review,selector);
        const candidate=access.proposed,base=group.original_target.target;
        const difference=access.reps_change==null?'次数不可比':access.reps_change===0?'与上次实绩相同':
          '比上次实绩'+(access.reps_change>0?'多 ':'少 ')+Math.abs(access.reps_change)+' 次';
        const change=targetQuantity(base);
        const summary=(change?'从 '+change+'改为':'改为')+'固定 '+candidate.reps_max+' 次，'+
          basis.repetitions_origin+'，'+difference+'。';
        return `<section class="form-panel spaced hz-option" data-candidate-id="${esc(selector.id)}"
            data-source-id="${esc(basis.source_set_id)}" data-source-revision="${esc(source.revision)}">
          <h3>${esc(setLabel(inst,row,true))} · ${esc(scope)}</h3>
          <p class="helper">${esc(optionLabels[option.strategy]||'可选安排')}</p>
          <p>依据 · ${date(source.ended_at||source.started_at)} ${esc(sourceLabel)} · ${esc(unit)} ${observation(source)}</p>
          <div class="hz-option-plans">
            ${trialTarget('当前计划',group.original_target.target,unit)}
            ${trialTarget('采用后',candidate,unit)}
          </div>
          ${access.from_plan===0&&access.from_history===0?`<p>重量仍为 ${esc(loadReading(option.load,option.load_unit))}。</p>`:
            access.from_plan===access.from_history?
            `<p>相比原计划和上次实绩${esc(optionChange(access.from_plan,option.load_unit))}。</p>`:
            `<p>相比上次实绩${esc(optionChange(access.from_history,option.load_unit))}。<br>
             ${access.from_plan==null?'当前计划未指定负荷':'相比今天计划'+esc(optionChange(access.from_plan,option.load_unit))}。</p>`}
          <p>${esc(summary)}</p>
          ${checkPlan?`<p class="hz-option-check">${mustCheck?esc(access.checks.join('，'))+'。请先核对本组是否适合调整。':'已核对，尚未改动计划。'}</p>`:''}
          <details class="tight advice-summary"><summary>原组、许可与适用范围</summary>
            <p>${option.strategy==='repetition_progression'?'沿用这组的实绩负荷，次数取计划上限。':
              '按这台器械已登记的档位选重，次数取计划下限。'}</p>
            <p class="helper evidence-refs">本场实例 ${esc(action.instance_id)} · 目标组 ${esc(row.set_uuid)} · 修订 ${esc(row.revision)}</p>
            <p class="helper evidence-refs">原组 ${esc(basis.source_set_id)} · 修订 ${esc(source.revision)}</p>
            <p class="helper">${esc([basis.weight_origin,basis.repetitions_origin,basis.rir_origin].filter(Boolean).join('。'))}</p>
            ${(basis.rules||[]).map(rule=>`<p class="helper">${esc(rule.application_logic||rule.rule_id||'')} ${esc(rule.theory_id||'')} ${esc(rule.version||'')}</p>`).join('')}
            ${(option.limitations||[]).map(limit=>`<p class="helper">${esc(limit)}</p>`).join('')}
          </details>
          <p class="tight" id="option-scope-${esc(selector.id)}" data-testid="option-target">${esc(itemTitle(inst))} · ${esc(scope)} · ${esc(setLabel(inst,row,true))}</p>
          ${button(mustCheck?'check-option-plan':'apply-review-option',mustCheck?'已核对原计划，查看确认':'确认写入本组计划','primary full tight',
            `aria-describedby="option-scope-${esc(selector.id)}" data-id="${esc(row.set_uuid)}" data-group-index="${groupIndex}" data-option-index="${optionIndex}"
              data-control="${groupIndex}-${optionIndex}"`)}
        </section>`;
      }).join('')}
      ${options.length?reviewLinks(view,inst,action?.recent_reading?.focus_position):''}
      ${action?.goals?`<details class="tight"><summary>本动作的目标与来源</summary>${goalReading(action.goals,review.labels)}</details>`:''}
      ${adviceRefusals(action)}
      ${archivedAdvice(inst)}
      ${canRefresh?button('refresh-advice','重新核对本场','quiet spaced'):''}
      ${button('history-back','返回继续记录','secondary full spaced')}`};
  }

  // A confirmation belongs to this open view. Restoring input or replaying
  // an outstanding save in a new frame does not restore permission to end.
  let deleteReview=null, finishReview=null;
  function reviewedSet(){
    const target=deleteReview?.payload;
    if(!target||scope!==deleteReview.scope||current()?.session_uuid!==deleteReview.session||
       sid()!==target.session_id||current()?.deleted_at)return;
    return sets(instance(target.instance_id)||{}).find(r=>r.set_uuid===target.set_id);
  }
  function deleteDialog(){
    const row=reviewedSet(),same=row&&row.revision===deleteReview.payload.base_revision;
    const body=same?'删除后不再计入训练统计，可通过撤销恢复。':
      (row?'已更新为 '+observation(row)+'。':'本组已删除、移动或切换到其他训练。')+'请返回核对。';
    const cancel=activeSession(current())?'workbench':'detail';
    return '<div class="empty"><h3>删除这一组？</h3><p>'+(deleteReview?.label||'')+'</p><p>'+body+'</p>'+
      button('confirm-delete-set','确认删除本组','danger full',!same||pending?'disabled':'')+
      button(cancel,'取消，保留本组','secondary full tight',pending?'disabled':'')+'</div>';
  }
  function finishScope(){
    const s=current();
    if(!s||s.deleted_at)return null;
    // Keep tombstones and any unassigned records covered by the server digest.
    const moves=s.exercises||[], rows=s.sets??moves.flatMap(m=>m.sets||[]);
    return {scope,id:s.id,session:s.session_uuid,revision:s.revision,digest:s.child_digest,
      moves:moves.map(m=>[m.id,m.revision,m.deleted_at]),
      rows:Object.fromEntries(rows.map(r=>[JSON.stringify(r.set_uuid??r.id),{
        id:r.set_uuid,owner:r.session_exercise_id,revision:r.revision,deleted:r.deleted_at,state:r.completion_state
      }]))};
  }
  function finishDifference(review, latest=finishScope()){
    if(!review||!latest||review.scope!==latest.scope||review.id!==latest.id||review.session!==latest.session)
      return '请重新打开本场训练的结束摘要。';
    const changes=[];
    if(review.revision!==latest.revision)changes.push('场次信息已更新');
    if(JSON.stringify(review.moves)!==JSON.stringify(latest.moves))changes.push('动作已变更');
    const added=Object.keys(latest.rows).filter(k=>!Object.hasOwn(review.rows,k)).length;
    const removed=Object.keys(review.rows).filter(k=>!Object.hasOwn(latest.rows,k)).length;
    const changed=Object.keys(review.rows).filter(k=>Object.hasOwn(latest.rows,k)&&
      JSON.stringify(review.rows[k])!==JSON.stringify(latest.rows[k])).length;
    if(added)changes.push('新增 '+added+' 组');
    if(removed)changes.push('移除 '+removed+' 组');
    if(changed)changes.push('变更 '+changed+' 组');
    if(!changes.length&&review.digest!==latest.digest)changes.push('训练记录已更新');
    return changes.length?changes.join('，')+'。请返回训练核对，再重新打开摘要。':'';
  }
  function finish(){const s=current(),list=instances(),rows=list.flatMap(sets),completed=rows.filter(x=>x.completion_state==='completed').length,unfinished=rows.filter(x=>['draft','in_progress'].includes(x.completion_state)).length,f=ui.finish;
    const closed=!activeSession(s),difference=finishDifference(finishReview);
    const blocked=difference||closed&&(!f.reviewedClosed||ui.formErrors?.finish?.conflicted);
    const waiting=ui.endRequested||['end_session','revise_session_feedback'].includes(pending?.command.action);
    return {top:`${back('workbench')}<div class="title"><h1>${closed?'核对整场反馈':'结束这次训练'}</h1><div class="caption">${esc(s?.name||'自由训练')}</div></div>`,body:`${sessionConflict('finish')}${difference? `<p role="alert" class="notice error">${esc(difference)}</p>`:''}<div class="summary-grid" data-testid="finish-summary"><div class="summary-number"><strong>${completed}</strong><span>已完成组</span></div><div class="summary-number"><strong>${list.filter(x=>countComplete(x)>0).length}</strong><span>个已完成动作</span></div><div class="summary-number"><strong>${unfinished}</strong><span>未完成组</span></div></div><p class="helper">${unfinished?`${unfinished} 个未完成组未计入完成量。`:'已保存的实际记录会保留。'}</p><p class="helper">实际经过时间：${elapsed(s?.started_at,s?.ended_at)}${!completed?' · 没有完成组，本场不会计入完成训练次数。':''}</p>${closed?'<p class="helper">这场训练已经结束。补记只更新你改过的反馈，保留结束时刻和全部训练组。</p>':`<label class="spaced">未完成内容<select data-local="finish.draft_policy" ${waiting?'disabled':''} aria-label="未完成草稿处理"><option value="save" ${(!f.draft_policy||f.draft_policy==='save')?'selected':''}>保存未完成草稿后结束</option><option value="local" ${f.draft_policy==='local'?'selected':''}>只计已完成；待同步输入保留本机</option><option value="discard" ${f.draft_policy==='discard'?'selected':''}>结束并放弃未完成组</option></select></label>${f.draft_policy==='discard'?`<p class="helper">确认后将移除 ${unfinished} 个未完成组。更改先保存到修订历史，保存失败会保留本机输入。</p>`:''}`}<div class="form-panel stack spaced"><label>结束反馈（可选）<textarea data-local="finish.notes" ${waiting?'disabled':''} aria-label="结束反馈" placeholder="今天的感受、未完成原因…">${esc(f.notes??endFeedback(s))}</textarea></label><div class="form-grid"><label>整场 sRPE（可选）<input inputmode="decimal" type="text" data-local="finish.session_rpe" ${waiting?'disabled':''} value="${esc(f.session_rpe??'')}" placeholder="${f.rpe_scale==='borg6_20'?'6–20':f.rpe_scale==='rir_rpe10'?'1–10':'0–10'}" aria-label="整场sRPE"></label><label>实际时长（分钟，可选）<input inputmode="decimal" type="text" data-local="finish.duration_minutes" ${waiting?'disabled':''} value="${esc(f.duration_minutes??'')}" placeholder="留空保留未知" aria-label="整场实际时长"></label></div><label>评分量表<select data-local="finish.rpe_scale" ${waiting?'disabled':''} aria-label="整场评分量表">${Object.entries(sessionScales).map(([key,label])=>`<option value="${key}" ${(f.rpe_scale||'cr10')===key?'selected':''}>${label}</option>`).join('')}</select></label><p class="helper">整场主观用力与组 RIR 分开记录，均为可选。</p></div>`,footer:button('confirm-end',closed?'确认更新反馈':f.draft_policy==='discard'?`放弃 ${unfinished} 个未完成组并结束`:'确认结束训练','primary full',`data-testid="confirm-end-training" ${pending||waiting||blocked||ui.formRevisions?.finish!==s?.revision?'disabled':''}`)};}
  function sessionConflict(kind){
    const changed=kind==='finish'&&!activeSession(current())&&!ui.finish.reviewedClosed;
    const stale=kind==='finish'&&ui.formDirty?.finish&&ui.formRevisions?.finish!==current()?.revision;
    const error=ui.formErrors?.[kind]||(stale?{conflicted:true,message:'场次已更新，请核对已存内容。'}:changed?{conflicted:true,message:'这场训练已在另一处结束，请核对已存反馈。'}:null);
    const reviewed=ui.formReview?.[kind];
    return `${error?.conflicted?`<div class="notice error"><span>${esc(error.message)}</span></div>${button('review-form-conflict','核对最新训练信息','secondary full',`data-id="${kind}"`)}`:''}${reviewed?`<div class="conflict-panel"><strong>已读取最新保存内容</strong><p>${kind==='rename'?'训练名称：'+esc(reviewed.name):kind==='notes'?'训练备注：'+esc(reviewed.notes||'空'):esc(reviewed.name)+' · 训练备注 '+esc(reviewed.notes||'空')+' · 结束反馈 '+esc(reviewed.feedback||'空')+' · 整场评分 '+esc(reviewed.session_rpe??'未知')+' · '+esc(sessionScales[reviewed.scale]||'量表未知')+' · 时长 '+esc(reviewed.duration!=null?reviewed.duration/60+' 分钟':'未知')}</p><p class="helper">本地输入保留在下方。请对照后决定是否用它更新最新记录。</p>${button('rebase-form','保留本地输入，使用当前训练版本','secondary full tight',`data-id="${kind}"`)}</div>`:''}`;}
  function formView(kind){const s=current(),name=kind==='rename'?'修改训练名称':kind==='notes'?'训练备注':kind==='rest'?'休息计时':kind==='copy-session-choice'?'选择今天的训练':'训练更多操作';let body='';
    if(kind==='rename')body=`<label>训练名称<input data-local="rename" value="${esc(ui.rename??s?.name??'')}" aria-label="新的训练名称"></label>${button('save-name','保存名称','primary full spaced')}`;
    if(kind==='notes')body=`<label>训练备注<textarea data-local="notes" aria-label="训练备注">${esc(ui.notes??sessionNotes(s))}</textarea></label><p class="helper">先保存备注再结束；未提交的输入会保留在本浏览器。</p>${button('save-notes','保存备注','primary full spaced')}`;
    if(kind==='rest'){const timer=s?.rest_timer;body=`<div class="form-panel"><h3>组间休息</h3><div class="rest-clock" data-clock="rest">${restTime(timer)}</div><label>目标秒数（留空为正计时）<input inputmode="decimal" data-local="restTarget" value="${esc(ui.restTarget??'')}" placeholder="未设置" aria-label="休息目标秒数"></label>${button('timer-start','开始新的休息计时','primary full spaced')}${timer?`<div class="row wrap spaced">${button('timer-pause','暂停计时')}${button('timer-resume','继续计时')}${button('timer-skip','结束本次休息')}</div><label class="spaced">延长秒数<input inputmode="decimal" data-local="restExtension" value="${esc(ui.restExtension??'')}" placeholder="填写秒数" aria-label="延长休息秒数"></label>${button('timer-extend','延长计时','secondary full spaced')}`:''}<p class="helper spaced">这里是计时提示，不会自动记录为实际组前休息，也不会补造组开始时间。</p></div>`;}
    if(kind==='workout-more')body=`<div class="menu-list">${menu('copy-session','复制到今天','另建独立草稿，保留本场记录')}${menu('rest','休息计时','按实际操作开始、暂停、延长或结束')}${menu('pre-state','训练前状态','可选的疲劳、酸痛与不适记录')}${menu('session-details','会话详情与历史建议','实际时间、另存模板、冻结结果')}${menu('management','训练管理','模板、动作维护、导入导出、历史冲突、离线记录器')}${menu('health-overview','返回健康总览','本次训练会保留，可稍后继续')}${activeSession(s)?menu('abort-training','中断并保留记录','明确结束本场，保留已保存事实'):''}${menu('delete-session','删除本场训练','通过真实修订删除，可撤销')}</div>`;
    if(kind==='instance-more'){const inst=instance(ui.moreInstance);body=`<h2>${esc(inst?displayName(inst):'动作设置')}</h2><div class="menu-list spaced">${menu('instance-settings','动作条件与器械档位','负荷口径、器械、侧别、ROM、定义与顺序')}${menu('history-from-more','动作历史','最近两次及更早的全部已记录组')}${menu('advice-from-more','可选建议与依据','显式更新，输入不会被覆盖')}${menu('comparison-from-more','建议与实际对照','保留真实身份与原冻结结果')}</div>`;}
    if(kind==='session-more')body=`<div class="menu-list">${menu('session-details','会话详情与更正','时间、可选字段、另存模板与冻结结果')}${menu('delete-session','删除本场训练','真实删除，保留撤销入口')}${menu('management','历史与冲突管理','查看删除记录、撤销及历史修订')}</div>`;
    if(kind==='copy-session-choice'){const active=snap.active_sessions||[];body=`<div class="form-panel" data-testid="copy-session-options"><h2>已有进行中的训练</h2><p>继续记录现有训练，或把“${esc(ui.copySource?.name||s?.name)}”另开为独立副本。</p>${active.map(item=>button('continue-copy-active',`继续这场训练 · ${esc(item.name)}<small>${date(item.started_at,true)}</small>`,'secondary full spaced',`data-id="${esc(item.id)}"`)).join('')}${button('copy-session-separate','另开一场副本','primary full spaced',pending?'disabled':'')}<p class="helper spaced">已有草稿会保留。新旧场次的动作、组与实际记录分别保存。</p></div>`;}
    if(kind==='confirm-delete-set')body=deleteDialog();
    if(kind==='confirm-delete-session'){const target=ui.deleteSession||{name:s?.name,completed_sets:s?.completed_sets,exercise_count:instances().length};body=`<div class="empty" data-testid="session-delete-confirmation"><h3>删除“${esc(target.name||'自由训练')}”？</h3><p>${target.completed_sets||0} 组完成 · ${target.exercise_count||0} 个动作。本场记录将从日常列表和统计中排除，历史修订仍保留，可撤销。</p>${button('confirm-delete-session','确认删除本场训练','danger full',pending?'disabled':'')}${button('cancel-delete-session','取消，保留训练','secondary full tight',pending?'disabled':'')}</div>`;}
    return {top:`${back(kind==='confirm-delete-session'?'cancel-delete-session':activeSession(s)?'workbench':'detail')}<div class="title"><h1>${kind==='confirm-delete-session'?'删除训练':kind==='confirm-delete-set'?'删除训练组':name}</h1></div>`,body:sessionConflict(kind)+body};
  }
  function menu(action,title,description){return button(action,`<span><strong>${title}</strong><p>${description}</p></span>${I('next')}`,'');}
  function restTime(timer){if(!timer)return '尚未开始';if(timer.clock_anomaly||timer.elapsed_seconds==null)return '时间异常，请重新确认计时起点';let elapsedSec=Number(timer.elapsed_seconds||0);if(timer.state==='running'&&snap.now)elapsedSec+=Math.max(0,(Date.now()+clockOffset-new Date(snap.now).getTime())/1000);const target=timer.target_seconds;if(target!=null)elapsedSec=Math.max(0,Number(target)-elapsedSec);const sec=Math.floor(elapsedSec);return `${target!=null?'剩余 ':''}${String(Math.floor(sec/60)).padStart(2,'0')}:${String(sec%60).padStart(2,'0')}${timer.state==='paused'?' · 已暂停':timer.state==='skipped'?' · 已结束':''}`;}
  function nodeKey(node){
    if(node.nodeType!==1)return null;
    if(node.id)return `id:${node.id}`;
    // Each disclosure keeps its own expanded state across iframe updates.
    if(node.dataset.testid==='review-group')return `group:${JSON.stringify([node.dataset.instanceId,node.dataset.position])}`;
    if(node.dataset.candidateId)return `candidate:${node.dataset.candidateId}`;
    if(node.hasAttribute('data-testid'))return `test:${node.getAttribute('data-testid')}`;
    if(node.dataset.set)return `field:${node.dataset.set}:${node.dataset.field}`;
    // Calendar dates and alternate controls for one action have their own
    // semantic identities. Neither the day position nor mutable text is a key.
    if(node.dataset.action)return `action:${JSON.stringify([node.dataset.action,node.dataset.id??null,node.dataset.date??null,node.dataset.control??null])}`;
    return null;
  }
  function patchNode(old,next){
    if(old.nodeType!==next.nodeType||old.nodeName!==next.nodeName){old.replaceWith(next);return next;}
    if(old.nodeType===3){if(old.nodeValue!==next.nodeValue)old.nodeValue=next.nodeValue;return old;}
    // A network update must preserve disclosures the user opened or closed.
    const localAttribute=name=>old.nodeName==='DETAILS'&&name==='open';
    for(const attr of [...old.attributes])if(!localAttribute(attr.name)&&!next.hasAttribute(attr.name))old.removeAttribute(attr.name);
    for(const attr of [...next.attributes])if(!localAttribute(attr.name)&&old.getAttribute(attr.name)!==attr.value)old.setAttribute(attr.name,attr.value);
    const previous=[...old.childNodes],keyed=new Map(previous.map(n=>[nodeKey(n),n]).filter(([key])=>key));let cursor=old.firstChild;
    for(const child of [...next.childNodes]){const key=nodeKey(child);let match=key?keyed.get(key):cursor&&!nodeKey(cursor)&&cursor.nodeName===child.nodeName?cursor:null;
      if(match){if(key)keyed.delete(key);if(match!==cursor)old.insertBefore(match,cursor);match=patchNode(match,child);cursor=match.nextSibling;}else{old.insertBefore(child,cursor);}
    }
    while(cursor){const after=cursor.nextSibling;cursor.remove();cursor=after;}
    if(['INPUT','TEXTAREA','SELECT'].includes(old.nodeName)&&document.activeElement!==old&&old.value!==next.value)old.value=next.value;
    return old;
  }
  function render(){
    if(!loaded)return;
    const focused=document.activeElement,focusKey=focused?.dataset?.set?{set:focused.dataset.set,field:focused.dataset.field}:null;
    const sameView=ui.renderedView===ui.view;ui.renderedView=ui.view;
    let page;switch(ui.view){case'home':page=home();break;case'start':page=start();break;case'workbench':page=workout();break;case'detail':page=workout(true);break;case'catalog':page=catalog();break;case'history':page=history();break;case'review-history':page=reviewHistory();break;case'recent-sets':page=recentSets();break;case'advice':page=advice();break;case'finish':page=finish();break;default:page=formView(ui.view);}
    app.dataset.lastReceiptId=receipt?.id||'';app.dataset.lastReceiptStatus=receipt?.status||'';app.dataset.pendingId=pending?.command.id||'';
    const markup=`<main class="shell" data-testid="${page.testid||ui.view}"><header class="topbar">${page.top||''}</header>${page.filters?`<div class="filters">${page.filters}</div>`:''}<section class="scroll ${!page.footer?'no-footer':''}" aria-label="${ui.view==='catalog'?'动作选择内容':'训练内容'}"><div data-testid="operation-status">${banners()}</div>${page.body||''}</section>${page.footer?`<footer class="footer">${page.footer}</footer>`:''}</main>`;
    if(sameView&&app.firstElementChild&&document.createElement){const template=document.createElement('template');template.innerHTML=markup;patchNode(app.firstElementChild,template.content.firstElementChild);}else app.innerHTML=markup;
    if(ui.view==='catalog'&&pending?.command.action==='add_exercises')app.querySelectorAll('.catalog-list button').forEach(control=>{control.disabled=true;});
    resize();
    if(ui.scrollTo||ui.focusSet){
      const id=ui.scrollTo,set=ui.focusSet,view=ui.view,scope=recordScope();
      ui.scrollTo=null;ui.focusSet=null;
      // The parent applies setFrameHeight asynchronously. Scrolling before that
      // acknowledgement clamps to the previous, shorter picker viewport.
      const locate=(attempt=0)=>{
        if(ui.view!==view||recordScope()!==scope)return;
        if(globalThis.innerHeight<lastHeight-2&&attempt<120){
          requestAnimationFrame(()=>locate(attempt+1));
          return;
        }
        const target=set?app.querySelector(`[data-set="${CSS.escape(set)}"][data-field="load_value"]`):document.getElementById(id);
        const plan=id?.startsWith('review-plan-');
        if(!target||set&&(target.readOnly||target.disabled))return;
        target.scrollIntoView({block:set||plan||id?.startsWith('set-row-')?'center':'nearest'});
        if(set||plan)target.focus({preventScroll:true});
      };
      requestAnimationFrame(()=>locate());
    }
    else if(focusKey&&sameView&&document.activeElement!==focused){app.querySelector(`[data-set="${CSS.escape(focusKey.set)}"][data-field="${focusKey.field}"]`)?.focus({preventScroll:true});}
    persist();
  }
  function navigate(view){
    if(ui.view==='finish'&&view!=='finish'){
      if(['end_session','revise_session_feedback'].includes(pending?.command.action))return;
      ui.endRequested=false;finishReview=null;
    }
    if(ui.view==='confirm-delete-set'&&view!=='confirm-delete-set'){
      if(pending?.command.action==='delete_set')return;
      deleteReview=null;
    }
    ui.formDirty??={};ui.formRevisions??={};if(['rename','notes','finish'].includes(view)&&!ui.formDirty[view]){ui.formRevisions[view]=current()?.revision;if(view==='rename')ui.rename=current()?.name??'';if(view==='notes')ui.notes=sessionNotes(current());}
    if(view==='home')ui.session_id=sid()||ui.session_id;ui.view=view;ui.lastError=null;notice=null;persist();render();}
  function queryCatalog(refresh=false){if(ui.view!=='catalog'){ui.catalogQueued=false;return false;}if(!refresh&&Array.isArray(snap.catalog?.search_index)){ui.catalogQueued=false;render();return true;}if(pending){ui.catalogQueued=true;persist();return false;}ui.catalogQueued=false;return begin('catalog',{query:ui.query,regions:ui.region?[ui.region]:[],equipment_type:ui.equipment||null,view:ui.catalogView,offset:ui.offset||0,limit:30});}
  function legacy(view,id){const payload={view};if(['set_details'].includes(view)){payload.set_id=id;payload.id=id;}else if(['instance_settings','recommendations','comparison'].includes(view)){payload.instance_id=id;payload.id=id;}else if(view==='catalog_detail'){payload.exercise_id=id;payload.id=id;}else{payload.session_id=sid();payload.id=sid();}begin('legacy',payload);}
  function advanceFinish(command,receipt){
    const last=finishReview, latest=finishScope(), body=command.payload, data=receipt?.data;
    if(!latest||last?.waiting!==command.id||receipt?.id!==command.id||receipt.action!=='save_set'||
       data?.session_id!==last.id||data.set_uuid!==body.set_id||data.revision!==body.base_revision+1||
       !data.effects?.some(e=>e.identity===body.set_id&&e.new_revision===data.revision))return false;
    const next={...last,digest:latest.digest,rows:{...last.rows}};
    // Reconstruct the only changes proven by this receipt, then check the
    // full inventory. A digest read after a save can include another writer.
    for(const effect of data.effects){
      const key=JSON.stringify(effect.identity),row=next.rows[key];
      if(!row||effect.kind!=='set'||row.owner!==effect.instance_id||effect.deleted||
         effect.old_revision!==row.revision||effect.new_revision!==row.revision+1)return false;
      next.rows[key]={...row,revision:effect.new_revision};
    }
    if(finishDifference(next,latest))return false;
    finishReview=latest;
    return true;
  }
  function flushBeforeEnd(command,receipt){
    if(pending||!ui.endRequested||ui.view!=='finish')return;
    if(command?!advanceFinish(command,receipt):finishDifference(finishReview)){
      ui.endRequested=false;
      notice={kind:'error',text:'本场尚未结束。请核对保存回执和当前记录。'};
      render();return;
    }
    const f=ui.finish,changed=ui.finishEdited||{};
    if(!f.reviewedClosed&&f.draft_policy!=='local'){
      const unsaved=instances().flatMap(sets).find(row=>draft(row).dirty);
      if(unsaved){
        if(saveSet(unsaved.set_uuid,false))finishReview.waiting=pending.command.id;
        else ui.endRequested=false;
        return;
      }
    }
    const payload={session_id:finishReview.id,base_revision:finishReview.revision};
    if(changed.notes)payload.notes=f.notes??'';if(changed.session_rpe)payload.session_rpe=f.session_rpe===''?null:f.session_rpe??null;
    if(changed.session_rpe||changed.rpe_scale)payload.rpe_scale=f.rpe_scale||'cr10';
    if(changed.duration_minutes)payload.duration_minutes=f.duration_minutes===''?null:f.duration_minutes??null;
    if(!f.reviewedClosed)payload.expected_children=finishReview.digest;
    if(!f.reviewedClosed&&f.draft_policy==='discard')payload.discard_drafts=Object.fromEntries(
      Object.values(finishReview.rows).filter(r=>!r.deleted&&['draft','in_progress'].includes(r.state))
        .map(r=>[r.id,r.revision]));
    if(!begin(f.reviewedClosed?'revise_session_feedback':'end_session',payload))ui.endRequested=false;
  }
  // Persist the click instant in the command. A retry must never retime it.
  const clickedAt = () => new Date(Date.now()+clockOffset).toISOString();
  function markStart(id,cancel){
    const row=rowById(id),inst=instances().find(x=>sets(x).includes(row));
    if(pending||!activeSession(current())||!recordable(inst,row))return;
    if(cancel?row.completion_state!=='in_progress':row.completion_state!=='draft'||row.started_at)return;
    const payload={instance_id:inst.id,set_id:id,base_revision:draft(row).base_revision};
    if(!cancel){
      payload.started_at=clickedAt();
      if(roleOf(row))payload.set_type=roleOf(row);
      chooseRecord(inst,row);
    }
    begin(cancel?'cancel_set_start':'start_set',payload);
  }
  function saveSet(id,complete){
    const row=rowById(id),inst=instances().find(x=>sets(x).some(r=>r.set_uuid===id));
    if(!row||!inst)return;
    if(ui.setConflicts?.[id]){
      ui.endRequested=false;
      document.getElementById('set-row-'+id)?.querySelector('.row-error,.conflict-panel')?.scrollIntoView({block:'center'});
      return;
    }
    const d=draft(row),changes={...d.values};
    ['load_value','reps','duration_s','distance_m','rir','load_unit','rest_recorded_s'].forEach(f=>{
      if(Object.hasOwn(changes,f)&&changes[f]==='')changes[f]=null;
    });
    const correction=Boolean(ui.editing[id]);
    const actualEnd=changes.ended_at;
    delete changes.ended_at;
    return begin('save_set',{set_id:id,base_revision:d.base_revision,changes,complete,correction,
      ...(complete&&correction&&actualEnd?{ended_at:actualEnd}:{}),
      ...(d.conflictId?{conflict_id:d.conflictId,instance_id:inst.id,decision_basis:d.decisionBasis}:{}),
      ...(complete&&!correction?{ended_at:clickedAt()}:{})});
  }
  app.addEventListener('input',event=>{
    const node=event.target,key=node.dataset.condition,id=node.dataset.id;
    if(!key||!ui.freeForms?.[id])return;
    const form=ui.freeForms[id];form.values[key]=node.value;persist();
    const summary=node.closest('.free-record').querySelector('[data-differences]');
    summary.textContent='本次调整 '+(Object.keys(form.values).filter(k=>form.initial[k]!==form.values[k]).map(k=>freeFields[k]).join('、')||'尚无');
  });
  app.addEventListener('change',event=>{
    const node=event.target,id=node.dataset.freeSource;
    if(id){ui.freeSources??={};ui.freeSources[id]=node.value;if(ui.freeForms)delete ui.freeForms[id];persist();render()}
    if(node.dataset.condition==='equipment_instance_id')render();
  });
  app.addEventListener('input',event=>{
    const el=event.target;
    if(el.dataset.set&&el.dataset.field){
      const row=rowById(el.dataset.set);
      if(!row)return;
      const retained=saveLocal(row,el.dataset.field,el.value);
      const question=app.querySelector('[data-question="'+CSS.escape(row.set_uuid)+'"]');
      if(question)question.textContent=freeQuestion(row);
      const status=app.querySelector(`[data-draft-state="${CSS.escape(row.set_uuid)}"]`);
      if(status){
        status.textContent=retained?'仅存于本机，待同步':'未能保存在本机，请勿关闭';
        status.classList.add('dirty');
      }
      if(staleDraft(row,draft(row)))render();
      return;
    }
    if(el.dataset.local){
      const [key,field]=el.dataset.local.split('.');
      if(field){ui[key]??={};ui[key][field]=el.value;}else ui[key]=el.value;
      if(Object.hasOwn(forms,key)){
        ui.formDirty??={};ui.formRevisions??={};
        ui.formDirty[key]=true;ui.formRevisions[key]??=current()?.revision;
        if(key==='finish'){ui.finishEdited??={};ui.finishEdited[field]=true;}
        rememberForm(key);
      }
      persist();
      if(['start.template_id','finish.rpe_scale','finish.draft_policy'].includes(el.dataset.local))render();
      return;
    }
    if(el.dataset.search==='catalog'){
      ui.query=el.value;ui.offset=0;persist();clearTimeout(searchTimer);searchTimer=setTimeout(()=>queryCatalog(),180);
    }
  });
  app.addEventListener('change',event=>{const el=event.target;if(el.matches('[data-catalog-equipment]')){ui.equipment=el.value;ui.offset=0;queryCatalog();}if(el.dataset.field||el.dataset.local)el.dispatchEvent(new Event('input',{bubbles:true}));if(['load_unit','set_type'].includes(el.dataset.field))render();});
  app.addEventListener('focusin',event=>{
    const el=event.target;
    if(!el.matches('input,textarea,select'))return;
    if(el.dataset.set&&ui.view==='workbench'){
      const row=rowById(el.dataset.set),inst=instance(row?.session_exercise_id);
      if(recordable(inst,row)){
        chooseRecord(inst,row);
        // Update only the shortcuts above. Leave the focused form, cursor,
        // unsent values and any open disclosures untouched.
        const reading=app.querySelector('[data-testid="today-reading"]');
        if(reading){
          const template=document.createElement('template');
          template.innerHTML=todayReading(reviewState());
          if(template.content.firstElementChild)patchNode(reading,template.content.firstElementChild);
        }
        persist();
      }
    }
    setTimeout(()=>{if(document.activeElement===el)el.scrollIntoView({block:'nearest'});},150);
  });
  function focusBack(){
    app.querySelector('.topbar')?.scrollIntoView({block:'start'});
    app.querySelector('[data-action="history-back"]')?.focus({preventScroll:true});
  }
  function scrollingParent(){
    // The document sits in a same-origin iframe that grows to fit its contents.
    // Foreign embedders may hide frameElement. Use native focus then.
    for(let el=window.frameElement?.parentElement;el;el=el.parentElement){
      const overflow=el.ownerDocument.defaultView.getComputedStyle(el).overflowY;
      if(['auto','scroll'].includes(overflow)&&el.scrollHeight>el.clientHeight)return el;
    }
  }
  function rememberOrigin(el){
    const {action,id}=el.dataset;
    const selector=`[data-action="${action}"][data-id="${CSS.escape(id)}"]`;
    ui.historyOrigin={selector,index:[...app.querySelectorAll(selector)].indexOf(el),session:sid(),
      top:scrollingParent()?.scrollTop};
  }
  function returnToRecord(){
    const origin=ui.historyOrigin;
    delete ui.historyOrigin;
    const view=current()?(activeSession(current())?'workbench':'detail'):returnView;
    navigate(view);
    if(!origin||origin.session!==sid())return;
    const restore=(attempt=0)=>{
      if(ui.view!==view||origin.session!==sid())return;
      if(globalThis.innerHeight<lastHeight-2&&attempt<120){
        requestAnimationFrame(()=>restore(attempt+1));return;
      }
      const target=app.querySelectorAll(origin.selector)[origin.index];
      const scroller=scrollingParent();
      if(scroller&&Number.isFinite(origin.top)){
        scroller.scrollTop=origin.top;
        target?.focus({preventScroll:true});
      }else target?.focus();
    };
    requestAnimationFrame(()=>restore());
  }
  function closeSource(panel) {
    if(!panel)return;
    panel.open=false;
    const source=panel.querySelector('summary');
    source.focus({preventScroll:true});
    source.scrollIntoView({block:'nearest'});
  }
  // A disabled confirmation button loses focus to the frame body on redraw.
  window.addEventListener('keydown',event=>{
    if(event.key==='Escape'){
      const panel=event.target.closest?.('details[open]');
      if(panel){ event.preventDefault();closeSource(panel); }
      else if(['confirm-delete-set','finish'].includes(ui.view)){
        event.preventDefault();navigate(activeSession(current())?'workbench':'detail');
      }
      else if(['history','recent-sets','review-history','advice'].includes(ui.view)){
        event.preventDefault();returnToRecord();
      }
    }
  });
  app.addEventListener('click',event=>{const el=event.target.closest('[data-action]');if(!el||el.disabled)return;const a=el.dataset.action,id=el.dataset.id,s=current();
    if(a.startsWith('free-')){freeAction(a,id);return}
    if(a==='close-source'){closeSource(el.closest('details'));return;}
    if(a==='judgment-detail'){
      const detail=document.getElementById(id);
      if(detail){
        for(let panel=detail;panel;panel=panel.parentElement?.closest('details'))panel.open=true;
        detail.querySelector('summary')?.focus({preventScroll:true});
        detail.scrollIntoView({block:'nearest'});
      }
      return;
    }
    if(pending?.command.action==='add_exercises'&&(a.startsWith('catalog-')||a==='close-catalog'||a==='favorite')){notice={kind:'pending',text:'正在添加动作，保存后会返回训练页。'};render();return;}
    if(a==='retry-failed'){if(!pending&&ui.failedCommand){if(deliver({command:ui.failedCommand,draft_scope:snap.draft_scope??null,options:{}}))ui.failedCommand=null;}return;}if(a==='dismiss'){notice=null;render();return;}if(a==='retry'){retry();return;}if(a==='completed-noop')return;
    if(a==='recover-draft'){
      const copy=[...copies.values()].find(d=>d.edit===id);
      if(pending||!copy||copy.unassigned||copy.session_uuid!==(current()?.session_uuid||sid()))return;
      if(copy.form){
        const kind=copy.form;
        if(!Object.hasOwn(forms,kind)||copy.db_scope!==scope||!Number.isInteger(copy.base_revision))return;
        ui.formKeys??={};ui.formKeys[formSlot(kind)]=draftKey(copy);
        ui.formDirty??={};ui.formRevisions??={};
        ui.formDirty[kind]=true;ui.formRevisions[kind]=copy.base_revision;
        ui[kind]=clone(copy.values);
        if(kind==='finish'){
          ui.finishEdited=clone(copy.edited||{});ui.endRequested=false;finishReview=finishScope();
        }
        navigate(kind);return;
      }
      const row=rowById(copy.set_id);
      if(!row)return;
      ui.drafts[identity(row)]={...clone(copy),review:true};
      delete ui.conflictReview?.[row.set_uuid];delete ui.setConflicts?.[row.set_uuid];
      ui.lastError=null;ui.scrollTo='set-row-'+row.set_uuid;
      navigate(activeSession(current())?'workbench':'detail');return;
    }
    if(a==='review-local'||a==='discard-local'){
      const row=rowById(id),d=row&&ui.drafts[identity(row)];
      if(pending||!d?.dirty||d.edit!==el.dataset.edit)return;
      if(a==='review-local'){
        if(String(row.revision)!==el.dataset.revision)return;
        d.base_revision=row.revision;delete d.review;delete d.conflictId;delete d.decisionBasis;
        if(row.completion_state==='completed'||!activeSession(current()))ui.editing[id]=true;
        rememberDraft(row,d,true);
      }else{
        if(!rememberDraft(row,{...d,dirty:false}))return;
        delete ui.drafts[identity(row)];delete ui.editing[id];
      }
      render();return;
    }
    if(a==='review-form-conflict'){begin('session',{session_id:sid()},{reviewForm:id});return;}
    if(a==='rebase-form'){
      const reviewed=ui.formReview?.[id];
      if(!reviewed)return;
      ui.formRevisions??={};ui.formRevisions[id]=reviewed.revision;
      if(id==='finish'){
        const latest={notes:reviewed.feedback,session_rpe:reviewed.session_rpe??'',
          rpe_scale:reviewed.scale||'cr10',duration_minutes:reviewed.duration!=null?reviewed.duration/60:''};
        for(const [field,value] of Object.entries(latest)){
          if(!ui.finishEdited?.[field]&&!(field==='rpe_scale'&&ui.finishEdited?.session_rpe))ui.finish[field]=value;
        }
        ui.finish.reviewedClosed=reviewed.closed;
        if(reviewed.revision===current()?.revision)finishReview=finishScope();
      }
      delete ui.formReview[id];if(ui.formErrors)delete ui.formErrors[id];
      rememberForm(id);
      notice={kind:'ok',text:'已保留本地输入。请核对后再次确认。'};
      persist();render();return;
    }
    if(a==='review-conflict'){begin('session',{session_id:sid()},{reviewConflict:id});return;}
    if(a==='keep-current'||a==='rebase-draft'){
      const row=rowById(id),reviewed=ui.conflictReview?.[id];
      if(!row||!reviewed||pending)return;
      const d=draft(row),conflictId=ui.setConflicts?.[id]?.conflictId;
      if(a==='keep-current'){
        begin('keep_current_set',{set_id:id,instance_id:row.session_exercise_id,
          base_revision:reviewed.revision,conflict_id:conflictId,decision_basis:reviewed.server.decisions?.[conflictId]},{reviewed:{...d.values}});
        return;
      }
      d.base_revision=reviewed.revision;
      d.conflictId=conflictId;d.decisionBasis=reviewed.server.decisions?.[conflictId];
      d.dirty=true;delete d.review;rememberDraft(row,d,true);
      if(row.completion_state==='completed')ui.editing[id]=true;
      delete ui.conflictReview[id];
      delete ui.setConflicts?.[id];
      ui.lastError=null;
      notice={kind:'ok',text:'已保留本地输入。请核对数值后，点击完成或更正保存。'};
      render();return;
    }
    if(a==='copy-session'){ui.copySource={id:s.id,name:s.name,revision:s.revision,child_digest:s.child_digest};if((snap.active_sessions||[]).length)navigate('copy-session-choice');else begin('copy_session',{source_session_id:s.id,source_revision:s.revision,expected_children:s.child_digest});return;}
    if(a==='copy-session-separate'){begin('copy_session',{source_session_id:ui.copySource.id,source_revision:ui.copySource.revision,expected_children:ui.copySource.child_digest,allow_active:true});return;}
    if(['open-session','continue-copy-active','open-copy-source'].includes(a)){
      // A data-id attribute stringifies the local integer key. That text
      // can also be the stable UUID of an entirely different session.
      const calendar=Array.isArray(snap.calendar)?snap.calendar:(snap.calendar?.sessions||[]);
      const target=a==='open-copy-source'?s?.plan_snapshot?.copy_source:
        [...(snap.active_sessions||[]),...calendar,s].find(row=>row&&String(row.id)===String(id));
      const physical=a==='open-copy-source'?target?.session_id:target?.id;
      if(physical==null||String(physical)!==String(id))return;
      if(a==='continue-copy-active')delete ui.copySource;
      begin('session',{session_id:target.session_uuid??physical},{openSession:true});return;
    }
    if(a==='home'){navigate('home');return;}if(a==='workbench'){navigate('workbench');return;}if(a==='detail'){navigate('detail');return;}if(a==='open-start'){begin('start_session',{});return;}if(a==='open-plan'){navigate('start');return;}
    if(a==='prev-month'||a==='next-month'){const [y,m]=(snap.month||snap.today.slice(0,7)).split('-').map(Number),d=new Date(y,m-1+(a==='next-month'?1:-1),1);const month=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`;begin('calendar',{month,selected_date:`${month}-01`});return;}
    if(a==='select-date'){begin('calendar',{month:snap.month,selected_date:el.dataset.date});return;}
    if(a==='today'){begin('calendar',{month:snap.today.slice(0,7),selected_date:snap.today});return;}
    if(a==='start-region'){ui.start.region=ui.start.region===id?'':id;render();return;}if(a==='choose-free'){ui.start.template_id='';render();return;}
    if(a==='start-session'){begin('start_session',{region:ui.start.region||null,template_id:ui.start.template_id||null});return;}
    if(a==='open-catalog'){delete ui.catalogTarget;clearTimeout(searchTimer);ui.catalogReturnAnchor=instances().length?'add-exercises-entry':null;ui.view='catalog';ui.query='';ui.offset=0;render();queryCatalog(true);return;}
    if(a==='close-catalog'){delete ui.catalogTarget;clearTimeout(searchTimer);ui.catalogQueued=false;ui.scrollTo=ui.catalogReturnAnchor;navigate('workbench');return;}
    if(a==='catalog-clear'){ui.query='';ui.region='';ui.equipment='';ui.catalogView='all';ui.offset=0;queryCatalog();return;}
    if(a==='catalog-existing'){chooseRecord(instance(id));ui.expanded=id;delete ui.collapsed?.[id];ui.scrollTo=`exercise-card-${id}`;navigate('workbench');return;}
    if(a==='catalog-region'){ui.region=id;ui.offset=0;queryCatalog();return;}if(a==='catalog-view'){ui.catalogView=id;ui.offset=0;queryCatalog();return;}
    if(a==='catalog-prev'||a==='catalog-next'){ui.offset=Math.max(0,Number(ui.offset||0)+(a==='catalog-next'?1:-1)*30);queryCatalog();return;}
    if(a==='catalog-select'){clearTimeout(searchTimer);ui.catalogQueued=false;const item=(catalogResults().items||[]).find(x=>(x.exercise_id||x.id)===id);if(item&&s)begin('add_exercises',{session_id:sid(),base_revision:s.revision,exercises:[{exercise_id:id,...(ui.catalogTarget?{target_id:ui.catalogTarget}:{}),defer_conditions:!s.template_id,allow_repeat:instances().some(x=>x.catalog_id===id)}]});return;}
    if(a==='catalog-info'){ui.catalogDetail=ui.catalogDetail===id?null:id;render();return;}
    if(a==='catalog-detail-legacy'||a==='media-details'){legacy('catalog_detail',id);return;}
    if(a==='favorite'){const item=(catalogResults().items||[]).find(x=>(x.exercise_id||x.id)===id);begin('favorite',{exercise_id:id,enabled:!item?.favorite});return;}
    if(a==='toggle-card'){ui.collapsed??={};ui.collapsed[id]=!ui.collapsed[id];if(!ui.collapsed[id])chooseRecord(instance(id));render();return;}
    if(a==='move-up'||a==='move-down'){const ids=instances().map(x=>x.id),index=ids.indexOf(id),next=index+(a==='move-up'?-1:1);if(next>=0&&next<ids.length){[ids[index],ids[next]]=[ids[next],ids[index]];begin('reorder_exercises',{session_id:sid(),base_revision:s.revision,instance_ids:ids});}return;}
    if(a==='add-set'){const inst=instance(id);begin('add_set',{instance_id:id,base_revision:inst.revision});return;}
    if(a==='copy-last'){const inst=instance(id),rows=sets(inst);begin('add_set',{instance_id:id,base_revision:inst.revision,copy_from_set_id:rows.at(-1).set_uuid,source_revision:rows.at(-1).revision});return;}
    if(a==='set-menu'){ui.menus[id]=!ui.menus[id];render();return;}
    if(a==='start-set'||a==='cancel-set-start'){markStart(id,a==='cancel-set-start');return;}
    if(a==='complete-set'){saveSet(id,true);return;}if(a==='save-draft'){saveSet(id,false);return;}
    if(a==='edit-completed'){ui.editing[id]=true;draft(rowById(id));render();return;}if(a==='cancel-correction'){
      const row=rowById(id);if(!row||pending)return;
      if(!rememberDraft(row,{...draft(row),dirty:false}))return;
      delete ui.editing[id];delete ui.drafts[identity(row)];render();return;
    }
    if(a==='copy-row'){const inst=instance(el.dataset.instance);begin('add_set',{instance_id:inst.id,base_revision:inst.revision,copy_from_set_id:id,source_revision:rowById(id).revision});return;}
    if(a==='set-details'){legacy('set_details',id);return;}
    if(a==='delete-set'){
      const row=rowById(id),move=instances().find(m=>sets(m).includes(row));
      if(!row||!move||pending||ui.view==='confirm-delete-set')return;
      deleteReview={scope,session:s.session_uuid,label:esc(displayName(move))+' · '+observation(row),
        payload:{session_id:s.id,instance_id:move.id,set_id:row.set_uuid,base_revision:row.revision}};
      navigate('confirm-delete-set');return;
    }
    if(a==='confirm-delete-set'){
      const row=reviewedSet();
      if(!pending&&ui.view==='confirm-delete-set'&&row&&row.revision===deleteReview.payload.base_revision)
        begin('delete_set',deleteReview.payload,{nextView:activeSession(s)?'workbench':'detail'});
      return;
    }
    if(a==='home-delete-session'){const sessions=Array.isArray(snap.calendar)?snap.calendar:(snap.calendar?.sessions||[]),target=sessions.find(item=>String(item.id)===String(id));if(target){ui.deleteSession={session_id:target.id,base_revision:target.revision,expected_children:target.child_digest,name:target.name,completed_sets:target.completed_sets,exercise_count:target.exercise_count,return_view:'home'};navigate('confirm-delete-session');}return;}
    if(a==='delete-session'){if(s){ui.deleteSession={session_id:s.id,base_revision:s.revision,expected_children:s.child_digest,name:s.name,completed_sets:s.completed_sets,exercise_count:instances().length,return_view:activeSession(s)?'workbench':'detail'};navigate('confirm-delete-session');}return;}
    if(a==='cancel-delete-session'){if(pending?.command.action==='delete_session')return;const next=ui.deleteSession?.return_view||'home';delete ui.deleteSession;navigate(next);return;}
    if(a==='confirm-delete-session'){const target=ui.deleteSession;if(target)begin('delete_session',{session_id:target.session_id,base_revision:target.base_revision,expected_children:target.expected_children});return;}
    if(a==='undo'){if(ui.undo)begin('undo',{event_id:ui.undo.event_id,base_revision:ui.undo.revision||1});return;}
    if(['history','recent-sets','review-history','advice','view-review-options'].includes(a))rememberOrigin(el);
    if(a==='history'||a==='history-from-more'){
      if(pending)return;
      ui.historyInstance=id||ui.moreInstance;
      returnView=activeSession(s)?'workbench':'detail';
      ui.view='history';
      begin('history',{instance_id:ui.historyInstance});
      focusBack();
      return;
    }
    if(a==='locate-action'){
      const inst=instance(id);
      if(inst&&!inst.replaced_by_instance_id){
        delete ui.collapsed?.[id];
        ui.scrollTo='review-plan-'+id;
        ui.view='workbench';render();
      }
      return;
    }
    if(a==='record-next'||a==='record-plan'||a==='new-draft'){
      if(!activeSession(s)||el.dataset.scope!==recordScope())return;
      const {target,first,empty}=recordChoices(ui.view==='advice'?instance(ui.historyInstance):null);
      if(a==='new-draft'){
        if(empty&&String(empty.id)===id)begin('add_set',{instance_id:id,base_revision:empty.revision});
        return;
      }
      const entry=a==='record-plan'?first:target;
      if(entry&&String(entry.inst.id)===id&&entry.row.set_uuid===el.dataset.setId){
        chooseRecord(entry.inst,entry.row);
        delete ui.collapsed?.[id];ui.expanded=id;ui.focusSet=entry.row.set_uuid;ui.scrollTo='set-row-'+ui.focusSet;
        ui.view='workbench';render();
      }
      return;
    }
    if(a==='recent-sets'){
      ui.historyInstance=id;
      navigate('recent-sets');
      focusBack();
      return;
    }
    if(['review-history','advice','advice-from-more','view-review-options'].includes(a)){
      ui.historyInstance=id||ui.moreInstance;
      checkedTrial=null;
      ui.optionSet=a==='view-review-options'?el.dataset.setId:null;
      returnView=activeSession(s)?'workbench':'detail';
      navigate(a==='review-history'?'review-history':'advice');
      focusBack();
      return;
    }
    if(a==='history-back'||a==='keep-plan'){returnToRecord();return;}
    if(a==='copy-history'||a==='confirm-copy'){
      const inst=instance(ui.historyInstance),history=snap.history;
      const row=history?.records?.find(item=>item.set_uuid===id);
      if(!row||history.instance_id!==inst?.id){notice={kind:'error',text:'历史已更新，请重新打开动作历史。'};render();return;}
      const payload={instance_id:inst.id,base_revision:history.instance_revision??inst.revision,source_set_id:id,source_revision:row.revision};
      if(row.copy_proposal?.changes?.length){
        if(a!=='confirm-copy'){ui.copyReview=payload;render();return;}
        if(Object.entries(payload).some(([k,v])=>ui.copyReview?.[k]!==v))return;
        payload.confirm_conditions=true;
      }
      delete ui.copyReview;begin('copy_history',payload);return;
    }
    if(a==='cancel-copy'){delete ui.copyReview;render();return;}
    if(a==='refresh-advice'){if(s&&reviewState().plan_revision)begin('session_review',{session_id:s.id,plan_revision:reviewState().plan_revision});return;}
    if(a==='check-option-plan'||a==='apply-review-option'){
      const view=reviewState();
      const selected=reviewOptions(reviewAction(ui.historyInstance)).find(({row,groupIndex,optionIndex})=>
        row.set_uuid===id&&(!ui.optionSet||ui.optionSet===id)&&groupIndex===Number(el.dataset.groupIndex)&&
        optionIndex===Number(el.dataset.optionIndex));
      if(!selected)return;
      const r=selected.row,checkPlan=selected.option.confirmation.status==='check_plan';
      const checking=a==='check-option-plan';
      if(checking&&!checkPlan)return;
      if(!checking&&checkPlan&&checkedTrial?.key!==checkedOption(view.review,selected.selector))return;
      const checkId=checkedTrial?.event;
      checkedTrial=null;
      begin(checking?'check_session_review_option':'apply_session_review_option',{session_id:sid(),
        candidate_id:selected.selector.id,
        ...(checkPlan?{checked_plan_candidate_id:selected.selector.id}:{}),
        ...(checkPlan&&!checking?{check_event_id:checkId}:{}),
        set_id:r.set_uuid,instance_id:ui.historyInstance,review_id:view.review.review_id,plan_revision:view.plan_revision,
        base_revision:r.revision,group_index:Number(el.dataset.groupIndex),option_index:Number(el.dataset.optionIndex)},
        checking?{}:{nextView:'workbench'});
      return;
    }
    if(a==='history-details'){legacy('comparison',ui.historyInstance);return;}
    if(a==='open-finish'){
      if(pending||ui.view==='finish'||!s)return;
      if(!ui.formDirty?.finish){
        ui.finish={notes:endFeedback(s),session_rpe:s.session_rpe??'',rpe_scale:s.session_rpe_scale||'cr10',
          duration_minutes:s.duration_seconds!=null?s.duration_seconds/60:''};ui.finishEdited={};
      }
      finishReview=finishScope();ui.endRequested=false;navigate('finish');return;
    }
    if(a==='confirm-end'){
      if(pending||ui.endRequested||ui.view!=='finish'||finishDifference(finishReview)||
         ui.formRevisions?.finish!==finishReview.revision||Boolean(ui.finish.reviewedClosed)===Boolean(activeSession(s)))return;
      ui.endRequested=true;flushBeforeEnd();return;
    }
    if(a==='rename'||a==='notes'||a==='rest'||a==='workout-more'||a==='session-more'){navigate(a);return;}
    if(a==='save-name'){begin('update_session',{session_id:sid(),base_revision:ui.formRevisions?.rename||s.revision,changes:{name:ui.rename??s.name}},{nextView:'workbench'});return;}
    if(a==='save-notes'){begin('update_session',{session_id:sid(),base_revision:ui.formRevisions?.notes||s.revision,changes:{notes:ui.notes??''}},{nextView:'workbench'});return;}
    if(a==='instance-more'){ui.moreInstance=id;navigate('instance-more');return;}
    if(a==='instance-settings'){legacy('instance_settings',ui.moreInstance);return;}
    if(a==='comparison'||a==='comparison-from-more'){legacy('comparison',id||ui.moreInstance);return;}
    if(a==='pre-state'){
      if(id)begin('legacy',{view:'pre_state',session_id:sid(),symptom_id:id});
      else legacy('pre_state');
      return;
    }
    if(a==='session-details'){legacy('session_details');return;}
    if(a==='progress'){begin('legacy',{view:'progress',catalog_id:id||null});return;}
    if(a==='management'){legacy('management');return;}
    if(a==='week-review'&&!activeSession(s)&&s?.started_at){begin('workspace',{workspace:'复盘',session_uuid:s.session_uuid});return;}
    if(a==='health-overview'){begin('workspace',{workspace:'导入与总览'});return;}
    if(a==='abort-training'){begin('abort_session',{session_id:sid(),base_revision:s.revision,expected_children:s.child_digest},{nextView:'detail'});return;}
    if(a.startsWith('timer-')){const action=a.slice(6);begin('timer',{session_id:sid(),base_revision:s.revision,action,target_seconds:action==='start'?(ui.restTarget||null):action==='extend'?(ui.restExtension||null):null});return;}
  });
  window.addEventListener('message',event=>{
    if(event.source!==window.parent||event.data?.type!=='streamlit:render')return;
    const args=event.data.args||{},next=args.snapshot||{};if(!next.db_scope)return;
    setAppearance(args.appearance);
    const first=!loaded||scope!==next.db_scope;snap=next;receipt=args.receipt||snap.receipt||null;clockOffset=snap.now?new Date(snap.now).getTime()-Date.now():0;
    if(first){scope=next.db_scope;loaded=true;ui=initialUI();pending=null;notice=null;catalogLoadedAt=0;load();if(!ui.session_id&&sid())ui.session_id=sid();}
    if(current()){activateSessionForms(current());if(current().deleted_at&&ui.view!=='home'){ui.view='detail';notice={kind:'error',text:'本场训练已删除。可在历史管理中撤销，本地输入不会覆盖删除状态。'};}}
    if(receipt)finishReceipt(receipt);
    if(!current()&&['workbench','detail','catalog','finish','history','review-history','recent-sets','advice','notes','rename','instance-more','workout-more','rest'].includes(ui.view)&&ui.session_id&&!pending){begin('session',{session_id:ui.session_id});return;}
    if(args.open_record && args.open_record!==ui.lastOpenedRecord && current()){
      ui.lastOpenedRecord=args.open_record;ui.session_id=sid();ui.legacyReturn=false;
      ui.view=activeSession(current())?'workbench':'detail';ui.scrollTo=null;
    }
    if(ui.legacyReturn){ui.legacyReturn=false;if(!['home','start'].includes(ui.view))ui.view=activeSession(current())?'workbench':'detail';}
    render();
  });
  window.addEventListener('resize',resize);
  window.addEventListener('beforeunload',event=>{
    if(storageError&&event){event.preventDefault();event.returnValue=true;}
  });
  setInterval(()=>{
    const s=current();const sessionClock=app.querySelector('[data-clock="session"]');if(sessionClock&&s)sessionClock.textContent=elapsed(s.started_at,s.ended_at);
    const restClock=app.querySelector('[data-clock="rest"]');if(restClock)restClock.textContent=restTime(s?.rest_timer);
    if(ui.view==='catalog'&&!pending&&Date.now()-catalogLoadedAt>60000)queryCatalog(true);
    if(['workbench','detail','advice'].includes(ui.view)&&['running','slow'].includes(reviewState().job?.status)&&!pending)
      st('streamlit:setComponentValue',{value:{id:uid(),action:'session_review_status',delivery:Date.now()}});
    if(pending&&Date.now()-pending.started>10000&&!app.querySelector('[data-action="retry"]'))render();
  },1000);
  st('streamlit:componentReady',{apiVersion:1});
  if(globalThis.ResizeObserver)new ResizeObserver(resize).observe(app);
  resize();
})();
