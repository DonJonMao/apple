/* Drive independent component frames with one persistent browser origin. */
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(path.join(__dirname,'../../src/healthzip/ui/strength_component/workbench.js'),'utf8');
const v1='healthzip.strength.v1:activation', id='session:set';
const drafts=origin=>origin.records('draft'), pending=origin=>origin.records('pending');
function storage(){
  const data=new Map();
  return {
    get length(){return data.size}, key:i=>[...data.keys()][i],
    getItem:k=>data.get(k)??null,
    setItem(k,v){if(this.deny?.(k))throw Error('QuotaExceededError');data.set(k,v)},
    removeItem(k){this.beforeRemove?.(k);data.delete(k)},
    records:kind=>[...data].filter(([k])=>k.includes(':'+kind+':')).map(([,v])=>JSON.parse(v))
  };
}
function frame(origin,name,tab=storage(),activation={}){
  let sequence=0;
  const messages=[], queue=[], handlers={};
  const listen=(event,fn)=>{handlers[event]=fn};
  const parent={postMessage:m=>{if(m.type==='streamlit:setComponentValue')messages.push(structuredClone(m.value))}};
  const app={dataset:{},addEventListener:listen,getBoundingClientRect:()=>({height:660}),
    querySelector:()=>null,querySelectorAll:()=>[]};
  vm.runInNewContext(source,{
    localStorage:origin, sessionStorage:tab, crypto:{randomUUID:()=>name+(++sequence)},
    window:{parent,addEventListener:listen,screen:{availHeight:844}},
    document:{getElementById:k=>k==='app'?app:null,activeElement:null},
    queueMicrotask:fn=>queue.push(fn),setInterval:()=>{},requestAnimationFrame:()=>{},CSS:{escape:v=>v}
  });
  const row={set_uuid:'set',session_exercise_id:'exercise',completion_state:'draft',revision:1,reps:12};
  const snapshot={db_scope:'activation',draft_scope:'file',calendar:[],today:'2026-12-01',month:'2026-12',
    session:{id:'session',session_uuid:'session',revision:1,session_status:'in_progress',
      exercises:[{id:'exercise',sets:[row],exercise:{name:'合成动作'},condition:{}}]}};
  Object.assign(snapshot,activation);
  function render(receipt){
    handlers.message({source:parent,data:{type:'streamlit:render',args:structuredClone({snapshot,receipt})}});
    while(queue.length)queue.shift()();
  }
  const click=(action,id='set',extra={})=>handlers.click({target:{closest:()=>({dataset:{action,id,...extra}})}});
  const input=(value,field='reps')=>handlers.input({target:{dataset:{set:row.set_uuid,field},value}});
  const local=(key,value)=>handlers.input({target:{dataset:{local:key},value}});
  const state=()=>JSON.parse(tab.getItem('healthzip.strength.v1:'+snapshot.db_scope));
  render();click('workbench');
  return {messages,app,snapshot,row,render,input,local,click,tab,state,draft:()=>state().drafts[id],
    close:()=>handlers.beforeunload(),ack:(id,revision=2)=>render({id,action:'save_set',status:'saved',
      data:{set_uuid:'set',revision}})};
}

test('idle and older tabs cannot erase independent pending operations, including during unload',()=>{
  const origin=storage(),a=frame(origin,'a'),b=frame(origin,'b'),idle=frame(origin,'idle');
  a.input('45','load_value');a.input('9');a.input('0','rir');a.click('save-draft');
  b.input('7');b.click('save-draft');
  a.close();b.close();idle.render();idle.close();
  assert.deepEqual(pending(origin).map(p=>p.command.id).sort(),['a1','b1']);
  assert.deepEqual(drafts(origin).map(d=>d.values.reps).sort(),['7','9']);
  const c=frame(origin,'c');
  assert.equal(c.messages.length,0);
  assert.match(c.app.innerHTML,/2 个请求/);
  const first=c.state().pending.command, second=first.id==='a1'?'b1':'a1';
  c.click('retry');
  assert.deepEqual(c.messages[0].payload,first.payload);
  assert.equal(c.messages[0].id,first.id);
  c.ack(first.id);
  assert.equal(c.state().pending.command.id,second);
  c.ack(first.id); // late repeat, cannot confirm the next operation
  assert.deepEqual(pending(origin).map(p=>p.command.id),[second]);
  c.click('retry');c.ack(second);
  assert.equal(pending(origin).length,0);
  assert.equal(drafts(origin).length,0);
  const reopened=frame(origin,'a-again',a.tab);
  assert.equal(reopened.state().pending,null);
  assert.equal(reopened.draft().dirty,false);
});

test('a new edit between reading and retiring one copy survives an acknowledgement in another tab',()=>{
  const origin=storage(),a=frame(origin,'a');
  a.input('9');a.click('save-draft');
  const b=frame(origin,'b');
  origin.beforeRemove=k=>{
    if(k.includes(':draft:')){delete origin.beforeRemove;a.input('10');}
  };
  b.ack('a1');
  assert.deepEqual(drafts(origin).map(d=>d.values.reps),['10']);
  assert.equal(frame(origin,'c').draft().values.reps,'10');
  a.click('retry');
  assert.equal(pending(origin).length,0);
  assert.equal(a.messages.length,1);
  assert.equal(a.state().pending,null);
  assert.match(a.app.innerHTML,/可能已在另一页处理/);
  assert.doesNotMatch(a.app.innerHTML,/浏览器无法可靠存取/);
  a.input('11');a.click('save-draft');
  assert.equal(a.messages.at(-1).id,'a2');
  assert.equal(a.messages.at(-1).payload.changes.reps,'11');
});

test('only sent fields clear on a valid receipt, even when data changes in flight',()=>{
  const origin=storage(),h=frame(origin,'a');
  h.input('0','rir');h.input('9');h.click('save-draft');
  h.input('11');
  for(const changed of [{id:'b'},{action:'delete_set'},{db_scope:'other'},{data:{set_uuid:'other',revision:2}}]){
    h.render({id:'a1',action:'save_set',status:'saved',data:{set_uuid:'set',revision:2},...changed});
    assert.equal(pending(origin).length,1);
    assert.equal(h.draft().values.reps,'11');
  }
  h.row.revision=2;h.row.reps=9;h.ack('a1');
  assert.equal(pending(origin).length,0);
  assert.deepEqual(drafts(origin).map(d=>d.values),[{reps:'11'}]);
  assert.equal(frame(origin,'b').draft().base_revision,2);
});

test('same group drafts from distinct sources are selectable without writing server data',()=>{
  const origin=storage(),a=frame(origin,'a'),b=frame(origin,'b');
  a.input('7');b.input('9');
  const c=frame(origin,'c'), other=drafts(origin).find(d=>d.edit!==c.draft().edit);
  assert.match(c.app.innerHTML,/取回这份输入/);
  c.click('recover-draft',other.edit);
  assert.equal(c.draft().values.reps,other.values.reps);
  assert.equal(drafts(origin).length,2);
  c.click('save-draft');
  assert.equal(c.messages.length,0);
  c.click('review-local','set',{revision:'1',edit:c.draft().edit});
  c.click('save-draft');
  assert.equal(c.messages[0].payload.changes.reps,other.values.reps);
});

test('delete, reload, undo requires explicit comparison of local 9 against restored 12',()=>{
  const origin=storage(),a=frame(origin,'a');
  a.input('9');a.row.deleted_at='later';a.row.revision=2;a.render();
  assert.match(a.app.innerHTML,/已删除组/);
  assert.equal(a.draft().values.reps,'9');
  const b=frame(origin,'b');
  b.row.revision=3;b.render();
  assert.match(b.app.innerHTML,/版本 3.*12 次/);
  assert.match(b.app.innerHTML,/原版本 1.*9 次/);
  b.click('save-draft');
  assert.equal(b.messages.length,0);
  b.click('review-local','set',{revision:'2',edit:b.draft().edit});
  assert.equal(b.draft().base_revision,1);
  b.click('review-local','set',{revision:'3',edit:b.draft().edit});
  assert.equal(b.messages.length,0);
  b.click('save-draft');
  assert.equal(b.messages[0].payload.base_revision,3);
  assert.equal(b.messages[0].payload.changes.reps,'9');
});

test('v1 storage imports once, stale tab caches cannot resurrect its request after acknowledgement',()=>{
  const origin=storage(),tab=storage();
  const old=JSON.stringify({draft_scope:'file',formSessionKey:'session',drafts:{
    [id]:{values:{reps:'9',rir:'0'},dirty:true,base_revision:1}},
    pending:{command:{action:'save_set',id:'original',db_scope:'activation',
      payload:{set_id:'set',base_revision:1,changes:{reps:'9',rir:'0'}}}}});
  origin.setItem(v1,old);tab.setItem(v1,old);
  const a=frame(origin,'a');
  assert.equal(pending(origin).length,1);
  assert.equal(drafts(origin).length,1);
  a.click('retry');assert.equal(a.messages[0].id,'original');
  a.ack('original');
  const b=frame(origin,'b',tab);
  assert.equal(b.state().pending,null);
  assert.equal(b.draft().dirty,false);
  assert.equal(pending(origin).length,0);
  assert.equal(drafts(origin).length,0);
});

test('the same physical file on a new activation requires review, another file never sees the draft',()=>{
  const origin=storage(),h=frame(origin,'a');
  h.input('9');h.click('save-draft');
  h.snapshot.db_scope='b';h.render();
  assert.match(h.app.innerHTML,/未自动重发/);
  h.click('save-draft');
  assert.equal(h.messages.length,1);
  assert.equal(h.state().pending,null);
  assert.equal(h.draft().values.reps,'9');
  h.snapshot.db_scope='c';h.snapshot.draft_scope='elsewhere';h.render();
  assert.equal(h.state().unverified,undefined);
  assert.doesNotMatch(h.app.innerHTML,/取回这份输入/);
  assert.equal(h.draft()?.dirty,undefined);
  assert.equal(pending(origin)[0].command.db_scope,'activation');
});

test('failed writes never send a request, remove an earlier recoverable edit or display a saved state',()=>{
  const origin=storage(),h=frame(origin,'a');
  h.input('9');origin.deny=()=>true;
  h.input('11');h.click('save-draft');
  assert.equal(h.messages.length,0);
  assert.equal(pending(origin).length,0);
  assert.equal(drafts(origin)[0].values.reps,'9');
  assert.match(h.app.innerHTML,/未能保存在本机/);
  assert.match(h.app.innerHTML,/本次操作未发出/);
  assert.match(h.app.innerHTML,/value="11"/);
});

test('null file keys never make unrelated workspaces visible',()=>{
  const origin=storage(),a=frame(origin,'a',storage(),{draft_scope:null});
  a.input('9');a.click('save-draft');
  const b=frame(origin,'b',storage(),{draft_scope:null,db_scope:'other'});
  assert.equal(b.state().pending,null);
  assert.equal(b.draft().dirty,false);
  assert.doesNotMatch(b.app.innerHTML,/核对本地记录|上次启用/);
});

test('ambiguous session and set IDs never alias, including after reload and a literal percent escape',()=>{
  const origin=storage(),a=frame(origin,'a');
  function show(h,session,set){
    h.snapshot.session.id=h.snapshot.session.session_uuid=session;
    h.row.set_uuid=set;h.render();
  }
  show(a,'A:b','c');a.input('19');
  show(a,'A','b:c');a.click('save-draft','b:c');
  assert.deepEqual(a.messages[0].payload.changes,{});
  a.render({id:'a1',action:'save_set',status:'saved',data:{set_uuid:'b:c',revision:2}});
  a.input('8');
  show(a,'A%3Ab','c');a.input('5');
  const b=frame(origin,'b');
  for(const [session,set,reps] of [['A','b:c','8'],['A:b','c','19'],['A%3Ab','c','5']]){
    show(b,session,set);
    b.click('save-draft',set);
    const cmd=b.messages.at(-1);
    assert.deepEqual(cmd.payload.changes,{reps});
    b.render({id:cmd.id,action:cmd.action,status:'saved',data:{set_uuid:set,revision:2}});
  }
});

test('ambiguous v1 keys remain readable evidence without automatic attribution',()=>{
  const origin=storage();
  origin.setItem(v1,JSON.stringify({draft_scope:'file',formSessionKey:'A:b',
    drafts:{'A:b:c':{dirty:true,base_revision:1,values:{reps:'19'}}}}));
  const h=frame(origin,'a');
  h.snapshot.session.session_uuid='A:b';h.row.set_uuid='c';h.render();
  assert.match(h.app.innerHTML,/旧版组号有歧义/);
  assert.match(h.app.innerHTML,/19/);
  assert.doesNotMatch(h.app.innerHTML,/取回这份输入/);
  h.click('save-draft','c');
  assert.deepEqual(h.messages[0].payload.changes,{});
  assert.equal(drafts(origin)[0].values.reps,'19');
});

test('notes, explicit clears and end feedback have separate recoverable versions across lifetimes',()=>{
  const origin=storage(),a=frame(origin,'a'),b=frame(origin,'b');
  a.click('notes');a.local('notes','我的备注');
  a.click('open-finish');a.local('finish.notes','结束反馈');
  b.click('notes');b.local('notes','');
  a.close();b.close();
  const c=frame(origin,'c');
  const entries=drafts(origin);
  assert.equal(entries.length,3);
  assert.match(c.app.innerHTML,/我的备注/);
  c.click('recover-draft',entries.find(d=>d.values==='').edit);
  c.click('save-notes');
  assert.equal(c.messages[0].payload.changes.notes,'');
  c.render({id:'c1',action:'update_session',status:'saved',data:{revision:2}});
  assert.equal(drafts(origin).length,2);
  c.click('recover-draft',entries.find(d=>d.form==='finish').edit);
  assert.equal(c.state().finish.notes,'结束反馈');
  assert.equal(c.state().formRevisions.finish,1);
  assert.equal(c.messages.length,1);
});
