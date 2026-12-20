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
    function load(revision,basis='external_total_kg'){
      return cacheSession({session_uuid:'s',session_status:'in_progress',revision:20,exercises:[
        {id:'bench',revision,exercise:{exercise_id:'press',definition_version:12,recording_mode:'repetitions'},
         condition:{load_basis:basis},sets:[{set_uuid:'prior',revision:5,completion_state:'draft'}]}
      ]});
    }
    ({state,current,addInstance,addDraft,load,saveSet,acceptReceipt,discardRejectedSet,enqueue})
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
