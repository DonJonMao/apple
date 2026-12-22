/* Exercise the shipped recorder's queue and bootstrap handlers on synthetic inputs. */
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const html = readFileSync(path.join(__dirname, '../../src/healthzip/ui/offline_recorder.html'), 'utf8');
const source = html.split('<script>')[1].split('</script>')[0].replace(/__[A-Z_]+_JSON__/g, '[]');

function recorder() {
  let seq = 0;
  const storage = new Map();
  const context = vm.createContext({
    document: {getElementById: () => ({})}, window: {addEventListener() {}},
    localStorage: {getItem: key => storage.get(key) ?? null, setItem: (key,v) => storage.set(key,v)},
    location: {protocol:'file:'}, crypto: {randomUUID: () => 'id-' + ++seq}, setTimeout() {},
    confirm: () => true,
  });
  vm.runInContext(source, context);
  return vm.runInContext(`
    releaseWriter=()=>{}; render=()=>{}; state=empty(); state.active='s';
    function load(revision,basis='external_total_kg',copy='A',patch={}){
      return cacheSession({session_uuid:'s',session_status:'in_progress',revision:20,offline_basis:'session'+copy,offline_origin:'origin'+copy,exercises:[
        {id:'bench',revision,offline_basis:'bench'+copy,exercise:{exercise_id:'press',definition_version:12,recording_mode:'repetitions'},
         condition:{load_basis:basis},sets:[{set_uuid:'prior',revision:5,completion_state:'draft',offline_basis:'set'+copy}]}
      ],...patch});
    }
    ({state,validateRecord,localTime,current,addInstance,addDraft,load,saveSet,acceptReceipt,discardRejectedSet,enqueue,deliveryStatus,closed,statusOf,measurement,isLocked,head,setKey,migrateDrafts,packet})
  `,context);
}

test('new exercise and template slots bind to instance revision one, not the catalog definition', () => {
  const r=recorder();
  r.load(4);
  const x=r.addInstance(r.current(), {exercise_id:'press',definition_version:12}, {}, {sets:[{},{}]});
  assert.equal(x.revision,1);
  const additions=r.state.outbox.filter(e=>e.operation==='add_set');
  assert.equal(additions.length,2);
  for(const e of additions)assert.equal(e.arguments.expected_exercise_revision,1);
});

test('reconnect and refusal retain the original load basis and values until explicit withdrawal', () => {
  const r=recorder();
  r.load(4);
  const x=r.current().exercises[0],row=r.addDraft(x);
  r.saveSet(x,row,{completion_state:'completed',reps:8,load_value:40});
  const event=r.state.outbox[0],wire=JSON.stringify(event.arguments);
  assert.equal(event.arguments.expected_exercise_revision,4);
  r.acceptReceipt(event,{status:'failed',error:'动作版本已变化'});
  r.load(5,'plates_per_side_kg');
  assert.equal(r.current().exercises[0].condition.load_basis,'external_total_kg');
  assert.equal(r.current().exercises[0].sets[1].actual.load_value,40);
  assert.equal(JSON.stringify(event.arguments),wire);
  const deletion=r.enqueue('delete_set',{set_id:row.uuid,base_revision:2});
  r.enqueue('undo_event',{original_event_id:deletion,base_revision:3});
  r.enqueue('edit_set',{set_id:'prior',base_revision:5});
  r.discardRejectedSet(event,r.current());
  assert.equal(r.state.outbox.length,1);
  assert.equal(r.state.outbox[0].arguments.set_id,'prior');
  assert.equal(x.sets.length,1);
});

test('a new bootstrap cannot move unsubmitted fields onto another revision', () => {
  for(const field of ['set','feedback']){
    const r=recorder();
    r.load(4);
    if(field==='set')r.current().exercises[0].sets[0].local_draft={load_value:'40'};
    else r.current().feedback_draft={feedback:'本机备注'};
    const saved=JSON.stringify(r.current());
    r.load(5,'plates_per_side_kg');
    assert.equal(JSON.stringify(r.current()),saved);
    delete r.current().feedback_draft;
    delete r.current().exercises[0].sets[0].local_draft;
    r.load(5,'plates_per_side_kg');
    r.addDraft(r.current().exercises[0]);
    assert.equal(r.state.outbox[0].arguments.expected_exercise_revision,5);
  }
});

test('legacy cache never guesses missing versions or changes a pending request', () => {
  for(const revision of [undefined,null,'7',false,0,1.5]){
    const r=recorder();
    r.load(revision);
    const x=r.current().exercises[0];
    assert.throws(()=>r.addDraft(x),/缺少动作版本/);
    assert.equal(x.sets.length,1);
    assert.equal(r.state.outbox.length,0);
    r.enqueue('add_set',{session_exercise_id:x.id,set_id:'legacy'});
    const saved=JSON.stringify(r.state.outbox);
    r.load(8);
    assert.equal(JSON.stringify(r.state.outbox),saved);
  }
});


test('reconnecting to a different copy at the same revision cannot adopt its write basis', () => {
  const r=recorder();
  r.load(4);
  const x=r.current().exercises[0], row=x.sets[0];
  row.local_draft={reps:'8',load_value:'40'};
  row.actual.load_unit='kg';
  r.load(4,'plates_per_side_kg','B');
  assert.equal(r.current().exercises[0].condition.load_basis,'external_total_kg');
  r.saveSet(x,row,{completion_state:'completed',reps:8,load_value:40});
  const event=r.state.outbox[0];
  assert.deepEqual({...event.arguments.expected_basis},{origin:'originA',exercise:'benchA',record:'setA'});
  const frozen=JSON.stringify(event.arguments);
  r.acceptReceipt(event,{status:'failed',error:'来源不同'});
  r.load(4,'plates_per_side_kg','B');
  assert.equal(JSON.stringify(event.arguments),frozen);
  assert.equal(row.actual.load_value,40);
});

test('successive offline edits depend on exact receipts, never on reconnect state', () => {
  const r=recorder();
  r.load(4);
  const x=r.addInstance(r.current(),{exercise_id:'press',definition_version:12},{});
  const row=r.addDraft(x);
  r.saveSet(x,row,{reps:8});
  r.saveSet(x,row,{reps:9});
  const [move,create,first,next]=r.state.outbox;
  assert.equal(move.arguments.expected_basis.session,'sessionA');
  assert.equal(create.arguments.expected_basis.exercise.after,move.event_id);
  assert.equal(first.arguments.expected_basis.record.after,create.event_id);
  assert.equal(next.arguments.expected_basis.record.after,first.event_id);
  r.acceptReceipt(move,{status:'applied',result:{id:x.id,offline_basis:'move-receipt'}});
  r.acceptReceipt(create,{status:'applied',result:{set_uuid:row.uuid,revision:1,offline_basis:'draft-receipt'}});
  r.load(4,'plates_per_side_kg','B');
  assert.equal(first.arguments.expected_basis.record,'draft-receipt');
  assert.equal(next.arguments.expected_basis.record.after,first.event_id);
  r.acceptReceipt(first,{status:'applied',result:{set_uuid:row.uuid,revision:2,offline_basis:'edit-receipt'}});
  assert.deepEqual({...next.arguments.expected_basis},
    {record:'edit-receipt',exercise:'move-receipt',origin:'originA'});
  assert.equal(row.actual.reps,9);
  assert.equal(r.state.outbox.length,1);
});

test('a visible unit becomes part of the first weighted submission, even when preselected', () => {
  for (const unit of ['kg','lb']) {
    const r=recorder();
    r.load(1);
    const x=r.current().exercises[0];
    r.saveSet(x,x.sets[0],{completion_state:'completed',load_value:60,reps:10,load_unit:unit});
    assert.equal(r.state.outbox[0].arguments.changes.load_unit,unit);
  }
});

test('a deleted session and its original draft are both recoverable without an editable ghost', () => {
  const r=recorder();
  r.load(1);
  const x=r.current().exercises[0];
  x.sets[0].local_draft={reps:'9'};
  r.load(1,'external_total_kg','A',{deleted_at:'2026-12-01T12:30:00+08:00',revision:21});
  assert.throws(()=>r.saveSet(x,x.sets[0],{completion_state:'completed',reps:9}),/删除/);
  assert.equal(r.state.outbox.length,0);
  assert.equal(x.sets[0].local_draft.reps,'9');
});

test('observed closure takes effect even with local note and set drafts', () => {
  for (const status of ['completed','aborted']) {
    const r=recorder();
    r.load(1);
    const s=r.current(),x=s.exercises[0],row=x.sets[0];
    row.local_draft={reps:'9'};
    s.feedback_draft={notes:'离线备注'};
    r.load(1,'external_total_kg','A',{revision:21,session_status:status,offline_basis:'after'});
    assert.ok(r.closed(s));
    assert.equal(s.status,status);
    assert.equal(s.feedback_draft.notes,'离线备注');
    assert.equal(row.local_draft.reps,'9');
    assert.throws(()=>r.saveSet(x,row,{completion_state:'completed',reps:9}),/结束/);
    assert.equal(r.state.outbox.length,0);
  }
});

test('a single receipt cannot verify a whole session and a known dispute blocks finish', () => {
  const r=recorder();
  r.load(1);
  const s=r.current();
  r.enqueue('edit_set',{set_id:'prior',base_revision:5});
  r.acceptReceipt(r.state.outbox[0],{status:'applied',result:{set_uuid:'prior',revision:6,offline_basis:'new'}});
  assert.doesNotMatch(r.deliveryStatus(s),/已同步/);
  r.load(1,'external_total_kg','A',{pending_conflicts:true});
  assert.ok(r.isLocked(s));
  assert.match(r.deliveryStatus(s),/核对/);
  r.load(1);
  assert.ok(!r.isLocked(s));
  assert.match(r.deliveryStatus(s),/已同步/);
});

test('old and new queues bind repeated delete/undo to one row across conflict resolution', () => {
  for (const legacy of [true,false]) {
    const r=recorder();
    r.load(1);
    const row=r.current().exercises[0].sets[0];
    for(let i=0;i<2;i++){
      row.delete_event_id=r.enqueue('delete_set',{set_id:'prior',base_revision:5+2*i});
      r.enqueue('undo_event',{original_event_id:row.delete_event_id,base_revision:6+2*i});
    }
    r.enqueue('edit_set',{set_id:'second',base_revision:1});
    const [first,undo,again,undoAgain,sibling]=r.state.outbox;
    const original=JSON.stringify(r.state.outbox.map(r.packet));
    if(legacy)for(const e of r.state.outbox)delete e.review_set;
    r.migrateDrafts();
    assert.equal(JSON.stringify(r.state.outbox.map(r.packet)),original);
    first.delivery='conflicted';
    r.state.conflicts.push({event_id:first.event_id,conflict_id:'c',current:{set_uuid:'prior'}});
    assert.ok(r.head(sibling));
    const decision={operation:'resolve_conflict',event_id:'d',session_key:'s',arguments:{conflict_id:'c'}};
    r.state.outbox.unshift(decision);
    r.acceptReceipt(decision,{status:'applied',result:{revision:6},authoritative:{set_uuid:'prior',revision:6,offline_basis:'fresh'}});
    assert.ok([undo,again,undoAgain].every(e=>e.delivery==='review'&&r.setKey(e)==='prior'));
    assert.ok(r.head(sibling));
    assert.equal(sibling.delivery,undefined);
  }
});

test('a rejected offline end keeps its original request and never claims desktop completion', () => {
  const r=recorder();
  r.load(1);
  const s=r.current();
  r.enqueue('end_session',{session_id:'s',base_revision:20,notes:'手机备注'});
  s.status='completed';
  const pending=r.state.outbox[0],original=JSON.stringify(r.packet(pending));
  r.acceptReceipt(pending,{status:'failed',error:'需核对'});
  assert.equal(r.statusOf(s),'ending');
  for(const pending_conflicts of [true,false]){
    r.load(1,'external_total_kg','A',{pending_conflicts});
    assert.equal(r.statusOf(s),'in_progress');
    assert.equal(s.status,'in_progress');
    assert.ok(r.closed(s));
    assert.doesNotMatch(r.deliveryStatus(s),/已同步/);
    assert.equal(JSON.stringify(r.packet(pending)),original);
  }
});

test('feedback drafts never inherit another scale, collection time, duration protocol or unproven context', () => {
  for(const patch of [
    {session_rpe:14,session_rpe_scale:'borg6_20',duration_seconds:600,duration_protocol:'watch'},
    {session_rpe_collected_at:'2026-12-20T08:00:00Z',duration_seconds:600},
    null,
  ]){
    const r=recorder();
    r.load(1);
    const s=r.current();
    s.feedback_draft={session_rpe:'8',minutes:'55',notes:'保留备注'};
    if(patch)s.draft_basis={session_rpe:r.measurement(s,'session_rpe'),minutes:r.measurement(s,'minutes')};
    r.load(1,'external_total_kg','A',{revision:21,session_status:'completed',offline_basis:'after',...patch});
    assert.deepEqual({...s.feedback_draft},{notes:'保留备注'});
    assert.deepEqual(Array.from(s.held_feedback,d=>d.value),['8','55']);
    assert.equal(s.session_rpe,patch?.session_rpe);
    assert.equal(s.duration_seconds,patch?.duration_seconds);
  }
});

test('an unchanged scale, clock and source retain the corresponding numerical drafts', () => {
  const r=recorder();
  r.load(1);
  const s=r.current();
  s.feedback_draft={session_rpe:'8',minutes:'55'};
  s.draft_basis={session_rpe:r.measurement(s,'session_rpe'),minutes:r.measurement(s,'minutes')};
  r.load(1,'external_total_kg','A',{session_status:'completed',revision:21,offline_basis:'after'});
  assert.deepEqual({...s.feedback_draft},{session_rpe:'8',minutes:'55'});
  assert.equal(s.held_feedback,undefined);
});


test('an observed historical session without a clock reopens without inventing a start', () => {
  for(const started_at of [null,'']){
    const r=recorder();
    r.load(1,'external_total_kg','A',{started_at});
    r.current().feedback_draft={notes:'待保存'};
    const restored=r.validateRecord(JSON.parse(JSON.stringify(r.state)));
    assert.equal(restored.sessions[0].feedback_draft.notes,'待保存');
    assert.equal(restored.sessions[0].started_at,started_at);
    assert.equal(r.localTime(started_at),'时间未知');
    delete restored.sessions[0].offline_origin;
    assert.throws(()=>r.validateRecord(restored),/不完整/);
  }
});

// Use the real enqueue, preflight persistence, receipt and retry paths. Only
// transport and presentation are substituted. No database state is simulated.
function delivery(){
  const storage=new Map(), sent=[];
  const context=vm.createContext({
    document:{getElementById:()=>({}),querySelector:()=>null},window:{addEventListener(){}},
    localStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v)},
    location:{protocol:'file:'},crypto:require('node:crypto'),setTimeout(){}, sent
  });
  vm.runInContext(source,context);
  return vm.runInContext(`
    releaseWriter=()=>{};render=()=>{};configuration=()=>{};
    state=empty();state.active='s';state.target={activation_id:'a',workspace_uuid:'w'};
    state.sessions=[{uuid:'s',status:'in_progress',exercises:[{id:'x',sets:[
      {uuid:'one',revision:1,actual:{reps:7}},{uuid:'two',revision:1,actual:{reps:8}}]}]}];
    const change=id=>enqueue('edit_set',{set_id:id,changes:{reps:11},base_revision:1});
    const initial=change('one');
    persist();
    const stored=()=>JSON.parse(localStorage.getItem(KEY));
    const run=reply=>{
      request=async(path,body)=>{
        const e=body.events[0],target={activation_id:body.activation_id,workspace_uuid:body.workspace_uuid};
        sent.push({wire:JSON.stringify(e),stored:stored(),target});
        const result={event_id:e.event_id,set_uuid:e.arguments.set_id,revision:2,reps:11,completion_state:'completed'};
        const receipt={...target,event_id:e.event_id,status:'applied',digest:'d',result,publication:'confirmed'};
        const response={...target,results:[receipt]};
        await reply(response,receipt);
        return response;
      };
      return sync();
    };
    ({state,stored,run,initial,change,sent,persist})
  `,context);
}

for(const [description,change] of Object.entries({
  'missing item':data=>data.results=[],
  'missing effect':(_,r)=>r.result={},
  'different event':(_,r)=>r.event_id='late',
  'different result':(_,r)=>r.result.event_id='late',
  'different set':(_,r)=>r.result.set_uuid='two',
  'different activation in item':(_,r)=>r.activation_id='older',
  'pending result':(_,r)=>r.publication='pending',
  'inconsistent current row':(_,r)=>r.current={...r.result,set_uuid:'two'},
  'duplicate response':(data,r)=>data.results.push(r),
})){
  test('unproved delivery retains original operation on '+description, async()=>{
    const phone=delivery();
    await phone.run(change);
    const pending=phone.stored().outbox;
    assert.equal(pending.length,1);
    assert.equal(pending[0].event_id,phone.initial);
    assert.equal(pending[0].delivery,'unknown');
    assert.equal(Object.keys(phone.stored().receipts).length,0);
    assert.equal(phone.stored().sessions[0].exercises[0].sets[1].actual.reps,8);
    await phone.run(()=>{});
    assert.equal(phone.sent[0].stored.outbox[0].delivery,'unknown');
    assert.equal(phone.sent[0].wire,phone.sent[1].wire);
    assert.equal(phone.stored().outbox.length,0);
    assert.equal(phone.stored().receipts[phone.initial].status,'applied');
  });
}

test('a new pairing starts no second send in an old delivery loop',async()=>{
  const phone=delivery();
  await phone.run(()=>{
    if(phone.sent.length>1)return;
    phone.state.target={activation_id:'b',workspace_uuid:'w'};
    phone.state.outbox=[];
    phone.state.active='t';
    phone.change('two');
    phone.persist();
  });
  assert.equal(phone.sent.length,1);
  assert.equal(phone.stored().outbox[0].arguments.set_id,'two');
  assert.equal(phone.stored().outbox[0].delivery,undefined);
  assert.equal(phone.stored().last_error??null,null);
});

test('pending publication and blocked predecessor do not release a successor',async()=>{
  for(const status of ['publication_pending','blocked','unknown']){
    const phone=delivery();
    phone.change('one');
    await phone.run((_,r)=>{r.status=status;delete r.result});
    assert.equal(phone.sent.length,1);
    assert.equal(phone.stored().outbox[0].delivery,status);
    assert.equal(phone.stored().outbox[1].previous_event_id,phone.initial);
    assert.equal(Object.keys(phone.stored().receipts).length,0);
  }
});
