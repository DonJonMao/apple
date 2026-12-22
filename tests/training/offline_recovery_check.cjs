/* Run the recorder's real pairing controls with detached HTTP snapshots. */
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');
const source=readFileSync(path.join(__dirname,'../../src/healthzip/ui/offline_recorder.html'),'utf8')
  .split('<script>')[1].split('</script>')[0].replace(/__[A-Z_]+_JSON__/g,'[]');
const copy=x=>JSON.parse(JSON.stringify(x));
const preview='按原请求核对备份缺口',pair='确认核对结果并重新配对';
const target=activation_id=>({workspace_uuid:'workspace',activation_id});
function desktop(activation,revision,reps,status='in_progress'){
  const row={set_uuid:'group',set_number:1,revision,reps,completion_state:'completed',offline_basis:'group'+reps};
  const move={id:'bench',exercise:{exercise_id:'press'},revision:1,condition:{},sets:[row],offline_basis:'bench'};
  const s={session_uuid:'s',revision,name:'合成',offline_basis:'session'+revision,offline_origin:'root',
    offline_children:'children'+reps,started_at:'2026-12-15T12:30:00+08:00',session_status:status,exercises:[move]};
  return {protocol:2,...target(activation),sessions:[s],templates:[],catalog:[],equipment:[]};
}
async function phone(){
  const storage=new Map(),controls=new Map(),fields={},calls=[];
  const web={data:desktop('old',2,10,'completed'),receipts:{},yes:true};
  const context=vm.createContext({
    document:{getElementById:id=>fields[id]??={}},window:{addEventListener(){}},
    localStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v)},
    location:{protocol:'file:'},crypto:require('node:crypto'),setTimeout(){},confirm:()=>web.yes
  });
  vm.runInContext(source,context);
  const h=vm.runInContext(`
    releaseWriter=()=>{};render=()=>{};state=empty();cachedMedia=async()=>{};
    ({
      get state(){return state},current,persist,enqueue,closed,deliveryStatus,connect,cacheSession,
      handlers(call,buttonFn){request=call;button=buttonFn;el=()=>({append(){}})},
      recovery(){renderRecovery({append(){}})},
      reboot(){readLatest()},
      set(){return current()?.exercises[0].sets[0]},
    })
  `,context);
  h.handlers(async(url,body)=>{
    calls.push({url,body:body&&copy(body)});
    if(url==='/v1/training/bootstrap'){
      if(web.wait){const wait=web.wait;delete web.wait;return wait}
      return copy(web.data);
    }
    assert.equal(url,'/v1/training/inspect','re-pairing never sends events');
    const {workspace_uuid,activation_id}=web.data;
    if(body.session_uuid)return {workspace_uuid,activation_id,session:web.older?copy(web.older):null};
    return copy({workspace_uuid,activation_id,event_id:body.event_id,status:'missing',...web.receipts[body.event_id]});
  },(_,text,fn)=>controls.set(text,fn));
  h.web=web;h.calls=calls;
  h.click=async label=>{
    controls.clear();h.recovery();
    assert.ok(controls.has(label),label);
    await controls.get(label)();
  };
  await h.connect();h.state.active='s';h.persist();
  web.data=desktop('new',1,7);
  return h;
}

test('a restored active 7 replaces a completed 10, including with an empty outbox after restart',async()=>{
  const h=await phone();
  assert.equal(h.closed(h.current()),true);
  await h.connect();assert.equal(h.set().actual.reps,10);
  await h.click(preview);
  h.web.yes=false;await h.click(pair);assert.equal(h.state.target.activation_id,'old');
  h.web.yes=true;await h.click(pair);
  assert.equal(h.state.archive[0].sessions[0].exercises[0].sets[0].actual.reps,10);
  assert.equal(h.set().actual.reps,7);
  h.reboot();
  for(let i=0;i<2;i++){
    await h.connect();
    assert.equal(h.current().received_revision,1);
    assert.equal(h.closed(h.current()),false);
    assert.equal(h.set().actual.reps,7);
    assert.match(h.deliveryStatus(h.current()),/版本 1/);
  }
});

test('an old proposal, verified receipt, gap and local inputs have distinct destinations',async()=>{
  const h=await phone();
  h.set().local_draft={reps:'11'};h.current().feedback_draft={notes:'原单'};
  h.state.receipts.gap={digest:'missing-proof',status:'applied'};
  const oldId=h.enqueue('edit_set',{set_id:'group',base_revision:2,changes:{reps:8}});
  const accepted={event_id:'old-ack',session_key:'s',delivery:'unknown',operation:'update_session',
    arguments:{session_id:'s',base_revision:1,changes:{notes:'核实'}}};
  h.state.outbox.unshift(accepted);
  h.web.receipts['old-ack']={verified:true,digest:'proof',status:'applied',
    result:{event_id:'old-ack',session_uuid:'s',revision:1,session_status:'in_progress',offline_basis:'session1',
      started_at:h.current().started_at,offline_origin:'root'}};
  const original=copy(h.state.outbox);
  h.persist();await h.connect();await h.click(preview);
  assert.deepEqual(copy(h.state.outbox),original);
  await h.click(pair);
  h.reboot();
  const old=h.state.archive[0],next=h.state.outbox[0];
  assert.deepEqual(copy(old.outbox),original);
  assert.equal(old.target.activation_id,'old');
  assert.equal(old.sessions[0].exercises[0].sets[0].local_draft.reps,'11');
  assert.equal(old.sessions[0].feedback_draft.notes,'原单');
  assert.deepEqual(copy(h.state.gaps),['gap']);
  assert.deepEqual(copy(h.state.receipts),{'old-ack':{digest:'proof',status:'applied'}});
  assert.equal(h.set().actual.reps,7);
  assert.equal(h.set().local_draft,undefined);
  assert.equal(h.current().feedback_draft,undefined);
  assert.equal(h.state.outbox.length,1);
  assert.notEqual(next.event_id,oldId);
  assert.equal(next.replaces,oldId);
  assert.deepEqual(copy(next.arguments),original[1].arguments);
  assert.equal(next.arguments.expected_basis.record,'group10');
});

test('an older active session is inspected outside bootstrap, an absent session cannot become an editable ghost',async()=>{
  for(const absent of [true,false]){
    const h=await phone();
    h.web.older=absent?null:h.web.data.sessions[0];
    h.web.data.sessions=[];
    h.set().local_draft={rir:'0'};h.persist();
    await h.connect();await h.click(preview);await h.click(pair);
    assert.ok(h.calls.some(c=>c.body?.session_uuid==='s'));
    assert.equal(h.current()?.uuid,absent?undefined:'s');
    assert.equal(h.state.archive[0].sessions[0].exercises[0].sets[0].local_draft.rir,'0');
    if(!absent)assert.equal(h.set().actual.reps,7);
  }
});

test('an older bootstrap cannot regress a child at the same parent revision or rewind a closed session',async()=>{
  const h=await phone();
  const latest=desktop('old',2,12,'completed').sessions[0];
  latest.exercises[0].sets[0].revision=3;
  h.cacheSession(latest);
  h.cacheSession(desktop('old',2,10,'completed').sessions[0]);
  assert.equal(h.set().actual.reps,12);
  assert.equal(h.set().received_revision,3);
  h.cacheSession(desktop('old',1,7).sessions[0]);
  assert.ok(h.closed(h.current()));
  assert.equal(h.set().actual.reps,12);
});

test('a delayed bootstrap cannot undo a completed pairing on the same path',async()=>{
  const h=await phone();
  let resolve;
  h.web.wait=new Promise(done=>{resolve=done});
  const late=h.connect();
  await h.connect();await h.click(preview);await h.click(pair);
  const newId=h.enqueue('edit_set',{set_id:'group',base_revision:1,changes:{reps:8}});
  h.persist();resolve(desktop('old',2,10,'completed'));
  await assert.rejects(late,/更新/);
  assert.equal(h.set().actual.reps,7);
  assert.equal(h.state.target.activation_id,'new');
  assert.equal(h.state.outbox[0].event_id,newId);
});

for(const change of ['session','workspace','activation','draft','wrong-receipt','unverified']){
  test('a second inspection rejects a changed '+change,async()=>{
    const h=await phone();
    const id=h.enqueue('edit_set',{set_id:'group',base_revision:2,changes:{reps:11}});
    h.state.outbox[0].delivery='unknown';
    h.set().local_draft={reps:'5'};h.persist();
    if(change==='unverified')h.web.receipts[id]={status:'applied',verified:false,digest:'other'};
    await h.connect();await h.click(preview);
    if(change==='session')h.web.data=desktop('new',2,8);
    if(change==='workspace')h.web.data.workspace_uuid='other';
    if(change==='activation')h.web.data.activation_id='third';
    if(change==='draft'){h.set().local_draft.reps='6';h.persist()}
    if(change==='wrong-receipt')h.web.receipts[id]={event_id:'wrong'};
    const before=h.calls.length;
    await assert.rejects(h.click(pair),/核对|变化/);
    if(change==='workspace'||change==='activation')assert.equal(h.calls.length,before+1);
    assert.equal(h.state.target.activation_id,'old');
    assert.equal(h.state.archive.length,0);
    assert.equal(h.state.outbox[0].event_id,id);
    assert.equal(h.state.outbox[0].delivery,'unknown');
    assert.equal(h.set().actual.reps,10);
  });
}
