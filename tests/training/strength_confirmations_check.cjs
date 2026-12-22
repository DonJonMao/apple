/* Drive the shipped handlers with detached server snapshots. The browser's
 * native keyboard and focus behavior is checked separately in Chromium. */
const assert = require('node:assert/strict');
const test = require('node:test');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture() {
  const handlers={}, storage=new Map(), tasks=[], commands=[];
  const listen=(name,fn)=>{handlers[name]=fn};
  const app={dataset:{},addEventListener:listen,getBoundingClientRect:()=>({height:600}),
    querySelector:()=>null,querySelectorAll:()=>[]};
  const parent={postMessage:m=>{if(m.type==='streamlit:setComponentValue')commands.push(structuredClone(m.value))}};
  const localStorage={getItem:k=>storage.get(k)??null, setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k),
    key:i=>[...storage.keys()][i],get length(){return storage.size}};
  const source=readFileSync(path.join(__dirname,'../../src/healthzip/ui/strength_component/workbench.js'),'utf8');
  let serial=0;
  vm.runInNewContext(source,{
    window:{parent,addEventListener:listen,screen:{availHeight:844}},
    document:{getElementById:id=>id==='app'?app:null,activeElement:null},
    localStorage,sessionStorage:localStorage,crypto:{randomUUID:()=>String(++serial)},
    queueMicrotask:fn=>tasks.push(fn),setInterval:()=>{},requestAnimationFrame:()=>{},CSS:{escape:v=>v}
  });
  const row={set_uuid:'x',session_id:3,session_exercise_id:'bench',revision:1,
             completion_state:'draft',reps:7,set_number:1};
  const move={id:'bench',revision:1,condition:{},exercise:{name:'卧推'},sets:[row]};
  const session={id:3,session_uuid:'A',name:'合成训练',session_status:'in_progress',revision:1,
                 exercises:[move],child_digest:'before'};
  const snapshot={db_scope:'synthetic',session,calendar:[],month:'2026-03',today:'2026-03-01'};
  function render(receipt) {
    handlers.message({source:parent,data:{type:'streamlit:render',args:structuredClone({snapshot,receipt})}});
    while(tasks.length)tasks.shift()();
  }
  function click(action,id) {
    handlers.click({target:{closest:()=>({dataset:{action,id}})}});
  }
  const input=(dataset,value)=>handlers.input({target:{dataset,value}});
  function save(id,revision) {
    const item=move.sets.find(r=>r.set_uuid===id);
    const command=commands.at(-1);
    assert.equal(command.action,'save_set');
    assert.equal(command.payload.set_id,id);
    Object.assign(item,{revision,reps:Number(command.payload.changes.reps)});
    session.child_digest+='-'+id;
    const effect={kind:'set',identity:id,instance_id:'bench',old_revision:revision-1,new_revision:revision,
                  deleted:false,event_id:'saved-'+id};
    return {id:command.id,action:'save_set',status:'saved',data:{...item,effects:[effect],event_id:effect.event_id}};
  }
  render();click('workbench');
  return {app,session,move,row,render,click,commands,save,
    escape:()=>handlers.keydown({key:'Escape',target:{},preventDefault(){}}),
    draft:(id='x')=>input({set:id,field:'reps'},'9'),
    policy:value=>input({local:'finish.draft_policy'},value)};
}

test('a deletion names one observed row, including on redraw and repeated confirmation',()=>{
  const h=fixture();
  h.click('delete-set','x');
  assert.match(h.app.innerHTML,/7 次/);
  h.render();
  h.click('confirm-delete-set');h.click('confirm-delete-set');
  assert.equal(h.commands.length,1);
  assert.deepEqual(h.commands[0].payload,{session_id:3,instance_id:'bench',set_id:'x',base_revision:1});
});

for(const change of ['edited','deleted','other-session','cancel']){
  test('stale deletion is inert after '+change,()=>{
    const h=fixture();h.click('delete-set','x');
    if(change==='cancel')h.escape();
    if(change==='edited')Object.assign(h.row,{reps:12,revision:2});
    if(change==='deleted')h.row.deleted_at='deleted';
    if(change==='other-session')h.session.session_uuid='B';
    h.render();h.click('confirm-delete-set');
    assert.equal(h.commands.length,0);
    if(change==='edited'){
      assert.match(h.app.innerHTML,/12 次/);
      h.click('workbench');h.click('delete-set','x');h.click('confirm-delete-set');
      assert.equal(h.commands[0].payload.base_revision,2);
    }
  });
}

test('each saved draft advances exactly its own revision, including reviewed discard',()=>{
  const h=fixture();h.move.sets.push({...h.row,set_uuid:'y',set_number:2});h.render();
  h.draft();h.draft('y');h.click('open-finish');h.policy('discard');
  h.click('confirm-end');h.click('confirm-end');
  const first=h.save('x',2);
  h.render({...first,id:'unrelated'});
  assert.equal(h.commands.length,1);
  h.render(first);h.render(first);
  const second=h.save('y',2);
  h.render(second);h.render(second);h.click('confirm-end');
  assert.deepEqual(h.commands.map(c=>c.action),['save_set','save_set','end_session']);
  assert.deepEqual(h.commands[2].payload,{session_id:3,base_revision:1,
    expected_children:'before-x-y',discard_drafts:{x:2,y:2}});
});

for(const change of ['append','same-count','action','parent','row','wrong-receipt','cancel']){
  test('draft receipt cannot authorize a different finish scope after '+change,()=>{
    const h=fixture();
    h.move.sets.push({...h.row,set_uuid:'y',set_number:2});h.render();
    h.draft();h.click('open-finish');h.click('confirm-end');
    const receipt=h.save('x',2);
    if(change==='append')h.move.sets.push({...h.row,set_uuid:'z'});
    if(change==='same-count')h.move.sets[1].revision++;
    if(change==='action')h.move.revision++;
    if(change==='parent')h.session.revision++;
    if(change==='row')h.row.revision++;
    if(change==='wrong-receipt')receipt.data.set_uuid='y';
    if(change==='cancel')h.click('workbench');
    h.render(receipt);
    assert.deepEqual(h.commands.map(c=>c.action),['save_set']);
    if(change==='append'){
      assert.match(h.app.innerHTML,/新增 1 组/);
      h.click('confirm-end');assert.equal(h.commands.length,1);
      h.click('workbench');h.click('open-finish');h.click('confirm-end');
      assert.equal(h.commands[1].action,'end_session');
    }
  });
}

test('a redraw before the first confirmation cannot replace its reviewed inventory',()=>{
  const h=fixture();h.click('open-finish');
  h.session.child_digest='changed';h.row.revision++;h.render();
  h.click('confirm-end');h.click('confirm-end');
  assert.equal(h.commands.length,0);
});
