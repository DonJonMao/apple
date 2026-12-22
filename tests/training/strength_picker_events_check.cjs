/* Execute the shipped component's event handlers without browser dependencies.
 * This checks transport/navigation/draft state; it is not layout or browser QA.
 */
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const source = readFileSync(process.env.HEALTHZIP_COMPONENT_SOURCE || path.join(__dirname,
  '../../src/healthzip/ui/strength_component/workbench.js'), 'utf8');

function exercise(id, catalogId, setId) {
  return { id, catalog_id: catalogId, catalog_active: true,
    exercise: { name: catalogId, recording_mode: 'repetitions' }, condition: {},
    sets: [{ set_uuid: setId, revision: 1, completion_state: 'draft' }] };
}
function harness(draft_scope) {
  const appEvents = {}, windowEvents = {}, storage = new Map(), messages = [], timers = new Map();
  let sequence = 0;
  const scroll = { scrollTop: 0 };
  const app = { dataset: {}, innerHTML: '', getBoundingClientRect: () => ({height:800}), addEventListener: (type, fn) => { appEvents[type] = fn; },
    querySelector: selector => selector === '.scroll' ? scroll : null,
    querySelectorAll: () => [] };
  const parent = { postMessage: message => { messages.push(message); } };
  const window = { parent, screen: { availHeight: 844 },
    addEventListener: (type, fn) => { windowEvents[type] = fn; } };
  const microtasks = [];
  vm.runInNewContext(source, {
    window, document: { getElementById: id => id === 'app' ? app : null, activeElement: null },
    localStorage: { getItem: key => storage.get(key) || null,
      setItem: (key, value) => { storage.set(key, value); } },
    sessionStorage: { getItem: key => storage.get(key) || null, setItem: (key, value) => storage.set(key, value) },
    crypto: { randomUUID: () => `request-${++sequence}` },
    requestAnimationFrame: () => {}, setInterval: () => {},
    setTimeout: fn => { const id = ++sequence; timers.set(id, fn); return id; },
    clearTimeout: id => timers.delete(id), queueMicrotask: fn => microtasks.push(fn),
    Intl, Date, CSS: { escape: value => value },
  });
  let snapshot = {
    db_scope: 'synthetic-picker', draft_scope, timezone_name: 'Asia/Shanghai',
    now: '2026-11-20T09:00:00+08:00', today: '2026-11-20', month: '2026-11',
    calendar: [], regions: [], equipment_types: [],
    session: { id: 'session-1', session_uuid: 'session-1', revision: 1,
      name: 'Synthetic training', session_status: 'in_progress',
      started_at: '2026-11-20T08:00:00+08:00',
      exercises: [exercise('original-instance', 'original-action', 'original-set')] },
    catalog: { items: [{ exercise_id: 'new-action', name: 'New action' },
      { exercise_id: 'original-action', name: 'Original action' }], total: 2 },
  };
  function render(receipt) {
    windowEvents.message({ source: parent, data: { type: 'streamlit:render',
      args: { snapshot, receipt } } });
    while (microtasks.length) microtasks.shift()();
  }
  function click(action, id, extra = {}) {
    const target = { dataset: { action, id, ...extra }, disabled: false };
    appEvents.click({ target: { closest: () => target } });
  }
  function input(field, value, set = 'original-set') {
    appEvents.input({ target: { dataset: { set, field }, value } });
  }
  const state = () => JSON.parse(storage.get('healthzip.strength.v1:'+snapshot.db_scope));
  const commands = () => messages.filter(m => m.type === 'streamlit:setComponentValue').map(m => m.value);
  function acknowledge(action, data = {}, status = 'saved') {
    const command = commands().at(-1);
    assert.equal(command.action, action);
    render({ id: command.id, action, status, data, message: status === 'error' ? 'Synthetic failure' : '' });
  }
  function openPicker() { click('open-catalog'); acknowledge('catalog', snapshot.catalog); }
  render(); click('workbench');
  return { click, input, state, commands, acknowledge, openPicker, snapshot, render,
    html: () => app.innerHTML,
    flushTimers: () => { const callbacks = [...timers.values()]; timers.clear(); callbacks.forEach(fn => fn()); },
    local: (local, value) => appEvents.input({target: {dataset: {local}, value}}),
    target: value => appEvents.input({ target: { dataset: { local: 'catalogTarget' }, value } }),
    search: value => appEvents.input({ target: { dataset: { search: 'catalog' }, value } }),
  };
}

function assertDraft(h) {
  const draft = h.state().drafts['session-1:original-set'];
  assert.deepEqual(draft.values, { load_value: '32.5', reps: '8', rir: '0' });
  assert.equal(draft.dirty, true);
  assert.equal(draft.base_revision, 1);
}
function fillDraft(h) { h.input('load_value', '32.5'); h.input('reps', '8'); h.input('rir', '0'); }

test('ordinary history keeps previous conditions and effort boundaries while advice shows signed body facts', () => {
  const h = harness();
  h.click('history', 'original-instance');
  h.snapshot.history = {instance_id: 'original-instance', latest_session: {
    occurred_at: '2026-11-17T18:00:00+08:00', session_status: 'completed'},
    records: [{load_value: 30, load_unit: 'kg', reps: 10, rir: 0,
      completion_state: 'completed', daily_comparability: {comparable: true}}],
    older_sessions: [{session_id: 'earlier', occurred_at: '2026-11-10T18:00:00+08:00', status: 'completed',
      records: [{load_value: 30, load_unit: 'kg', reps: 9, rir: 5, rir_qualifier: 'at_least',
        completion_state: 'completed', daily_comparability: {comparable: true}}]}]};
  h.acknowledge('history');
  assert.match(h.html(), /更早一次条件相符的训练/);
  assert.match(h.html(), /30 kg × 9 次 · RIR ≥5/);
  assert.match(h.html(), /30 kg × 10 次 · RIR 0/);
  assert.match(h.html(), /更早的全部同动作场次（1 场）/);
  h.click('history-back');
  const count = h.commands().length;
  h.click('advice', 'original-instance');
  assert.equal(h.commands().length, count); // A local view transition never issues another review.
  h.snapshot.advice = {instance_id: 'original-instance', issuance_phase: 'in_training_update',
    selected_exercise_phase: 'before_first_recorded_set',
    issuance_context_text: '本场训练已开始，动作 B 的首组尚未开始。',
    observation_scope: {selected_instance_id: 'original-instance', selected_instance_record_ids: [],
      session_started_record_ids: ['other-instance-set'], same_action_restriction_record_ids: ['other-instance-set'],
      unassigned_same_action_record_ids: []},
    created_at: '2026-11-20T18:05:00+08:00', issued_at: '2026-11-20T18:05:00+08:00',
    groups: [], body_reading: [{title: '向前 24 小时已观察睡眠', unit: 'min', valid_n: 1, total_n: 1,
      source_record_ids: ['health_sample:synthetic-1'], observations: [{value: 420, at: null,
        description: '区间并集；不能当作已确认的完整主睡眠'}]}]};
  h.render(); // A restored historical receipt arrives with the component snapshot.
  assert.doesNotMatch(h.html(), /apply-review-option/);
  assert.match(h.html(), /训练中更新/);
  assert.match(h.html(), /本场训练已开始，动作 B 的首组尚未开始/);
  assert.match(h.html(), /当前这次动作已开始 0 组。本场训练已开始 1 组/);
  assert.match(h.html(), /data-selected-record-ids="" data-session-record-ids="other-instance-set"/);
  assert.match(h.html(), /420 min/);
  assert.match(h.html(), /health_sample:synthetic-1/);
  h.snapshot.advice.observation_scope.unassigned_same_action_record_ids = ['legacy-unassigned-set'];
  h.snapshot.advice.selected_exercise_phase = 'unknown_instance_assignment';
  h.snapshot.advice.issuance_context_text = '当前这次暂无可确认的已开始组，部分同动作记录的实例归属未知。';
  h.render(); // A restored historical receipt arrives with the component snapshot.
  assert.doesNotMatch(h.html(), /apply-review-option/);
  assert.match(h.html(), /当前这次动作可确认已开始 0 组/);
  assert.match(h.html(), /另有 1 条同动作记录缺少实例身份/);
  assert.doesNotMatch(h.html(), /首组尚未开始/);
  h.snapshot.advice.instance_id = 'other-instance';
  h.render();
  assert.doesNotMatch(h.html(), /health_sample:synthetic-1/);
});

test('one selection returns to training, expands the acknowledged action and preserves inputs', () => {
  const h = harness(); fillDraft(h); h.openPicker();
  h.click('catalog-select', 'new-action');
  const command = h.commands().at(-1);
  assert.equal(command.action, 'add_exercises');
  assert.deepEqual(JSON.parse(JSON.stringify(command.payload.exercises)),
    [{ exercise_id: 'new-action', allow_repeat: false, defer_conditions: true }]);
  assert.equal(h.state().view, 'catalog'); // No saved state before acknowledgment.
  const count = h.commands().length;
  h.click('catalog-select', 'new-action');
  assert.equal(h.commands().length, count); // No second write while pending.
  h.snapshot.session.exercises.push(exercise('added-instance', 'new-action', 'new-set'));
  // A later, unrelated instance must not steal expansion from this receipt.
  h.snapshot.session.exercises.push(exercise('other-instance', 'other-action', 'other-set'));
  h.snapshot.session.revision = 2;
  h.acknowledge('add_exercises', { added_instance_ids: ['added-instance'] });
  assert.equal(h.state().view, 'workbench');
  assert.equal(h.state().expanded, 'added-instance');
  assert.equal(h.state().pending, null);
  assertDraft(h);
  const fresh = h.state().drafts['session-1:new-set'];
  assert.deepEqual(fresh.values, {});
  assert.equal(fresh.dirty, false);
  h.openPicker(); assert.equal(h.state().view, 'catalog'); assertDraft(h);
});

test('closing without selecting cancels queued search and preserves all existing fields', () => {
  const h = harness(); fillDraft(h); h.openPicker();
  const count = h.commands().length;
  h.search('a debounced query'); h.click('close-catalog'); h.flushTimers();
  assert.equal(h.commands().length, count);
  assert.equal(h.state().view, 'workbench');
  assertDraft(h);
  h.openPicker();
  assert.equal(h.commands().at(-1).payload.query, '');
});

test('failed addition stays in picker, accepts retry and makes repeated action explicit', () => {
  const h = harness(); fillDraft(h); h.openPicker();
  h.click('catalog-select', 'original-action');
  assert.equal(h.commands().at(-1).payload.exercises[0].allow_repeat, true);
  h.acknowledge('add_exercises', {}, 'error');
  assert.equal(h.state().view, 'catalog');
  assert.equal(h.state().pending, null); assertDraft(h);
  h.click('catalog-select', 'original-action');
  const firstDelivery = h.commands().at(-1);
  h.click('retry');
  const retry = h.commands().at(-1);
  assert.equal(retry.id, firstDelivery.id);
  assert.deepEqual(JSON.parse(JSON.stringify(retry.payload)), JSON.parse(JSON.stringify(firstDelivery.payload)));
  h.snapshot.session.exercises.push(exercise('repeated-instance', 'original-action', 'repeated-set'));
  h.acknowledge('add_exercises', { added_instance_ids: ['repeated-instance'] });
  assert.equal(h.state().view, 'workbench');
  assert.equal(h.state().expanded, 'repeated-instance'); assertDraft(h);
});

// Treat the server order, typed rows and real session/revision as inputs.
// No expected identity comes from the button or the recommendation.
function planned(order, observed, position = 1) {
  const h = harness();
  h.snapshot.session.exercises = order.map(([id, name, rows]) => {
    const item = exercise(id, name, null);
    item.condition = {equipment_instance_id: '设备-' + id, load_basis: 'external_total_kg'};
    item.sets = rows.map(([set_uuid, changes = {}], index) => ({
      set_uuid, session_exercise_id: id, revision: 1, set_number: index + 1,
      set_type: 'work', completion_state: 'draft', planned: {load_value: 20, load_unit:'kg'},
      ...changes,
    }));
    return item;
  });
  h.snapshot.session.template_id = 'template';
  h.snapshot.session_review = {status:'ready', plan_revision:'plan-1',
    review:{today_reading: {instance_id: observed, set_position: position, headline: '训练记录'},
      actions: h.snapshot.session.exercises.map((inst, i) => ({
        instance_id: inst.id, position:i, exercise_name:inst.exercise.name, original_plan:[],
        recent_reading:{focus_position:1, records:[{position:1}]}
      }))}};
  h.render();
  return h;
}

function recordEntry(h, instance, set, text) {
  const entry = h.html().match(/<button [^>]*data-action="record-next"[^>]*>[^<]+<\/button>/)?.[0];
  assert.ok(entry, 'missing recording button');
  assert.ok(entry.includes('data-id="' + instance + '"'), entry);
  assert.ok(entry.includes('data-set-id="' + set + '"'), entry);
  assert.match(entry, text);
  const accessibleName = entry.match(/aria-label="([^"]+)"/)?.[1];
  if (accessibleName) assert.equal(accessibleName, entry.split('>')[1].split('<')[0]);
}

test('observation follows incline in either plan order, recording follows the first input item', () => {
  const incline = ['i', '上斜', [['inc']]], bench = ['b','平板',[['flat']]], fly = ['f','夹胸',[['fly']]];
  for (const items of [[bench,fly,incline],[fly,incline,bench],[incline,bench,fly]]) {
    const h = planned(items, 'i');
    const [first, label, [[id]]] = items[0];
    recordEntry(h, first, id, new RegExp('记录' + label + '第 1 组'));
    if (first !== 'i') assert.match(h.html(), new RegExp('查看上斜 · 计划第 ' + (items.indexOf(incline)+1) + ' 项'));
    else assert.doesNotMatch(h.html(), /查看上斜 · 计划第/);
    h.click('recent-sets', 'i');
    assert.match(h.html(), /data-testid="recent-originals" data-instance-id="i"/);
    h.click('history-back');
    recordEntry(h, first, id, /第 1 组/);
    assert.equal(h.commands().length, 0);
  }
});

test('work-position history does not skip earlier work or warmup rows', () => {
  const h = planned([['bench','推举',[['a'], ['b'], ['c']]]], 'bench', 2);
  recordEntry(h, 'bench', 'a', /记录推举第 1 组/);
  assert.match(h.html(), /查看推举[^<]*第 2 个工作组/);
  const withWarmup = planned([['press','推举', [['warm', {set_type:'warmup'}], ['work1'], ['work2']]]], 'press', 2);
  recordEntry(withWarmup, 'press', 'warm', /热身/);
  withWarmup.snapshot.session.exercises[0].sets[0].completion_state = 'completed';
  withWarmup.snapshot.session_review.status = 'locked';
  withWarmup.render();
  recordEntry(withWarmup, 'press', 'work1', /第 1 个工作组/);
  assert.doesNotMatch(withWarmup.html(), /data-action="refresh-advice"/);
});

test('the first in-progress, local or saved draft takes priority over an untouched earlier row', () => {
  for (const fields of [{completion_state:'in_progress'}, {reps:5}, {load_value:0}]) {
    const h = planned([['a','划船',[['a1']]], ['b','下拉',[['b1', fields]]]], 'a');
    recordEntry(h, 'b', 'b1', /下拉/);
  }
  const h = planned([['a','划船',[['a1']]], ['b','下拉',[['b1']]], ['c','弯举',[['c1']]]], 'b');
  h.input('reps', '9', 'c1');
  h.render();
  h.click('recent-sets', 'b');
  h.click('history-back');
  recordEntry(h,'c','c1',/弯举/);
  assert.deepEqual(h.state().drafts['session-1:c1'].values, {reps:'9'});
  h.snapshot.session.exercises[2].sets[0].completion_state = 'skipped';
  h.render();
  recordEntry(h,'a','a1',/划船/);
  assert.equal(h.commands().length, 0);
});

test('deleted/replaced actions and terminal sets are never recording targets', () => {
  const h = planned([['old','旧动作',[['old1']]],['x','已删',[['deleted']]],['a','划船',[
    ['a1',{completion_state:'skipped'}],['a2',{completion_state:'completed'}],['a3',{completion_state:'aborted'}],
    ['a4',{deleted_at:'2026-11-20'}],['a5']]]], 'old');
  const [old, removed, live] = h.snapshot.session.exercises;
  old.replaced_by_instance_id = live.id;
  removed.deleted_at = '2026-11-20';
  h.render();
  recordEntry(h,'a','a5',/划船/);
  live.sets.at(-1).completion_state = 'completed';
  h.render();
  assert.doesNotMatch(h.html(), /data-action="record-next"/);
  h.snapshot.session.session_status = 'completed';
  live.sets.at(-1).completion_state = 'draft';
  h.render();
  assert.doesNotMatch(h.html(), /data-action="record-next"/);
});

test('manual selection resolves the exact same-name instance but keeps a plan-order way back', () => {
  const h = planned([['A','卧推',[['A1']]], ['B','卧推',[['B1']]]], 'B');
  recordEntry(h,'A','A1',/第 1 项/);
  h.click('toggle-card', 'B'); // collapse, then intentionally reopen
  h.click('toggle-card', 'B');
  recordEntry(h,'B','B1',/第 2 项/);
  assert.match(h.html(), /data-action="record-plan"[^>]*data-set-id="A1"/);
  assert.match(h.html(), /设备-A/);
  assert.match(h.html(), /设备-B/);
  h.snapshot.session_review.plan_revision = 'different-plan';
  h.render();
  recordEntry(h,'A','A1',/第 1 项/);
  assert.equal(h.commands().length, 0);
});

test('unplanned empty draft has no implied category or unit, new draft is explicit and separate', () => {
  const h = planned([['e','器械推举',[]],['a','肩推',[['a1',{planned:{},load_unit:null}]]]],'e');
  recordEntry(h,'a','a1',/肩推/);
  assert.match(h.html(), /单位待确认/);
  assert.doesNotMatch(h.html(), /data-new-draft="true"/);
  h.snapshot.session.exercises.pop();
  h.render();
  assert.match(h.html(), /新建[^<]*草稿/);
  assert.doesNotMatch(h.html(), /data-action="record-next"/);
  h.click('record-next', 'e', {newDraft:'true'});
  assert.equal(h.commands().length, 0);
});

test('machine levels read as settings in the plan and history, actual unit awaits confirmation', () => {
  const h = planned([['a','划船',[['a1',{planned:{load_value:4, load_unit:'level'}}]]]], 'a');
  h.snapshot.session.exercises[0].condition.load_basis = 'machine_setting';
  const action = h.snapshot.session_review.review.actions[0];
  action.original_plan = [{target: {load_value:4, load_unit:'level', reps_min:8, reps_max:12}}];
  action.history = {latest_session:{occurred_at:'2026-11-15T12:00:00+08:00'},
    records: [{reps:9, load_value:4, load_unit:'level', set_number:1}]};
  h.render();
  assert.match(h.html(), /本组计划：第 4 档/);
  assert.match(h.html(), /第 4 档 × 8–12 次/);
  assert.match(h.html(), /第 4 档 × 9 次/);
  assert.doesNotMatch(h.html(), /4 (level|kg)/);
  assert.match(h.html(), /实际单位待确认/);
  assert.doesNotMatch(h.html(), /value="level" selected/);
  assert.equal(h.commands().length, 0);
});

test('live explanation distinguishes the planned start from the observation; selected rows are respected', () => {
  const h = planned([['a','划船',[['a1']]], ['b','下拉',[['b1']]], ['c','弯举',[['c1']]]], 'c');
  h.snapshot.session_review.review.today_reading.reason = '弯举最近一次回落。';
  h.snapshot.session_review.review.today_reading.reassess = '恢复原水平时重新判断。';
  h.render();
  assert.match(h.html(), /按计划先记录划船第 1 组。轮到弯举时再核对/);
  const visible = h.html().split('<details class="review-reasons">')[0];
  assert.match(visible, /按计划先记录划船/);
  assert.match(visible, /恢复原水平时重新判断/);
  h.click('toggle-card', 'b');
  h.click('toggle-card', 'b');
  assert.match(h.html(), /当前记录入口指向下拉第 1 组/);
  assert.doesNotMatch(h.html(), /按计划先记录划船/);
  h.snapshot.session_review.review.actions[2].local_applicability = {status:'restricted',limitations:['pain']};
  h.render();
  assert.doesNotMatch(h.html(), /按计划先记录|轮到弯举/);
  assert.equal(h.commands().length, 0);
});

test('a changed plan retains a read-only link to the later observation and keeps the first record target', () => {
  const h=planned([['b','平板',[['first']]],['i','上斜',[['next'],['last']]]],'b');
  const today=h.snapshot.session_review.review.today_reading;
  Object.assign(today,{plan_check:true,action:'先核对平板',later_observation:{instance_id:'i',set_position:2}});
  h.render();
  assert.match(h.html(),/data-action="locate-action"[^>]*data-id="b"/);
  const controls=h.html().match(/data-testid="record-controls"[^]*?<\/div>/)[0];
  assert.match(controls,/data-action="recent-sets"[^>]*data-id="i"[^>]*>查看上斜 · 计划第 2 项/);
  recordEntry(h,'b','first',/平板第 1 组/);
  h.click('recent-sets','i');
  assert.match(h.html(),/data-testid="recent-originals" data-instance-id="i"/);
  h.click('history-back');
  assert.equal(h.commands().length,0);
  recordEntry(h,'b','first',/平板第 1 组/);
  h.snapshot.session_review.status='locked';
  h.render();
  assert.match(h.html(),/开练时的提示 · 先核对平板/);
  assert.doesNotMatch(h.html(),/data-testid="review-action"|>核对本场安排<|>查看上斜 · 计划第 2 项/);
  assert.equal(h.commands().length,0);
});

test('issued group details preserve original ordinals, recorded zero and missing rest without writing', () => {
  const h = planned([['a','划船',[['a1'],['a2']]],['b','划船',[['b1']]]], 'a', 2);
  const reading = h.snapshot.session_review.review.today_reading;
  Object.assign(reading, {
    current_plan:'今天划船第 1 组目标 8–10 次', group_changes:'第 2 组已换档', other_evidence:'另一台仍按旧档记录',
    groups:[{label:'划船 · 计划第 1 项第 2 组', instance_id:'a', set_position:2,
      plan:'本次约定休息 180 秒', points:[
        {id:'old2',position:2,revision:5,date:'2026-11-07',recorded_load:4,recorded_unit:'level',reps:8,rir:0,rest_recorded_s:null},
        {id:'later2',position:2,revision:1,date:'2026-11-10',recorded_load:4,recorded_unit:'level',reps:8,
          rir:2, rest_recorded_s:0, rest_recorded_method:'手填'},
      ]},
      {label:'划船 · 计划第 2 项第 1 组', instance_id:'b', set_position:1,
        points:[{id:'other',revision:4,position:1,rest_recorded_s:150,rir:3,reps:10}]},
    ],
  });
  h.input('reps','9','b1');
  h.render();
  const detail = h.html();
  for (const value of [reading.current_plan,reading.group_changes,reading.other_evidence]) assert.ok(detail.includes(value));
  assert.match(detail, /<details data-testid="review-groups"><summary>逐组核对计划与原记录/);
  assert.match(detail, /data-instance-id="a" data-position="2"[\s\S]*?data-source-id="old2" data-revision="5"/);
  assert.match(detail, /第 4 档 × 8 次 · RIR 0 · 实际休息未填/);
  assert.match(detail, /第 4 档 × 8 次 · RIR 2 · 实际休息 0 秒（手填）/);
  assert.match(detail, /data-instance-id="b" data-position="1"[\s\S]*?data-source-id="other" data-revision="4"/);
  assert.match(detail, /10 次 · RIR 3 · 实际休息 150 秒/);
  assert.doesNotMatch(detail, /实际休息 180 秒/);
  recordEntry(h,'b','b1',/第 2 项/);
  assert.deepEqual(h.state().drafts['session-1:b1'].values,{reps:'9'});
  assert.equal(h.commands().length,0);
});

test('a reached upper bound cannot produce a progression action without a live selector', () => {
  const h = planned([['bench','卧推',[['first']]]],'bench');
  const view = h.snapshot.session_review;
  Object.assign(view.review,{reading_permission:'permitted',plan_revision:view.plan_revision,session_uuid:'session-1'});
  view.review.today_reading.current_plan = '上次 12 次，达到上限';
  const action = view.review.actions[0];
  action.local_applicability = {instance_id:'bench',candidate_permitted:true};
  action.option_selectors = [];
  h.input('rir','0','first');
  h.render();
  assert.doesNotMatch(h.html(),/本组有可选进阶/);
  h.click('advice','bench');
  assert.match(h.html(),/当前没有获许可的数值选项/);
  h.click('apply-review-option','first',{groupIndex:'0',optionIndex:'1'});
  h.click('history-back');
  assert.deepEqual(h.state().drafts['session-1:first'].values,{rir:'0'});
  assert.equal(h.commands().length,0);
});

test('later observation on the same exercise opens the linked original work set before any other position', () => {
  const h=planned([['bench','卧推',[['first'],['next'],['last']]]],'bench',3);
  const review=h.snapshot.session_review.review;
  Object.assign(review.today_reading,{plan_check:true,later_observation:{
    instance_id:'bench',set_position:2,records:[{id:'original2'}]}});
  review.actions[0].recent_reading.records=[
    {position:2,record_refs:['original2'],revision:3,value:8,unit:'次',rir:0,rest_recorded_s:100},
    {position:2,record_refs:['unknown2'],revision:1,value:10,unit:'次'},
    {position:3,record_refs:['original3'],revision:1,value:12,unit:'次'},
  ];
  h.render();
  assert.match(h.html(),/查看卧推 · 原第 2 个工作组/);
  h.click('recent-sets','bench');
  assert.equal(h.html().match(/data-source-id="([^"]+)"/)[1],'original2');
  assert.match(h.html(),/RIR 0 · 实际休息 100 秒/);
  h.click('history-back');
  recordEntry(h,'bench','first',/卧推第 1 组/);
  assert.equal(h.commands().length,0);
});

test('the option, final confirmation and saved plan identify the correct side, equipment and work ordinal', () => {
  const h=planned([['row','单臂划船',[['r1']]]],'row'),view=h.snapshot.session_review;
  const inst=h.snapshot.session.exercises[0],row=inst.sets[0],action=view.review.actions[0];
  inst.condition.side='right';
  inst.equipment_instance_label='哑铃 <A>';
  Object.assign(view.review,{reading_permission:'permitted',plan_revision:view.plan_revision,session_uuid:'session-1'});
  const selector={instance_id:'row',target_set_uuid:'r1',id:'option-1',group_index:0,option_index:0};
  const option={strategy:'double_progression',load:22.5,load_unit:'kg',
    basis:{target_set_uuid:'r1',source_set_id:'prior',source_observation:{reps:12},repetitions_origin:'按原计划'},
    confirmation:{source_position:1,target_position:1,from_history:2.5,from_plan:2.5,
      proposed:{load_value:22.5,load_unit:'kg',reps_max:8,reps_min:8}}};
  Object.assign(action,{condition:{...inst.condition},local_applicability:{instance_id:'row',candidate_permitted:true},
    option_selectors:[selector],groups:[{set_uuid:'r1',original_target:{...row,target:row.planned},options:[option]}]});
  h.render();
  h.click('advice','row');
  assert.match(h.html(),/第 1 个工作组 · 右侧 · 哑铃 &lt;A&gt;/);
  assert.match(h.html(),/单臂划船 · 右侧 · 哑铃 &lt;A&gt; · 第 1 个工作组<\/p>\s*<button [^>]*apply-review-option/);
  inst.condition.side='left';
  h.render();
  assert.doesNotMatch(h.html(),/apply-review-option/);
  row.adopted_from=row.planned;
  row.adopted_scope={side:'right',equipment:inst.equipment_instance_label,position:1,changed:true};
  row.planned=option.confirmation.proposed;
  h.click('history-back');
  assert.match(h.html(),/左侧 · 哑铃 &lt;A&gt;[\s\S]*采纳时为右侧 · 哑铃 &lt;A&gt;，当时第 1 个工作组/);
  assert.equal(h.commands().length,0);
});

test('restricted non-work originals retain their role, recorded zero and revision', () => {
  const h=planned([['bench','平板卧推',[['b1']]]],'bench');
  h.snapshot.session_review.review.actions[0].history={
    restriction_records:[{set_uuid:'warm',revision:3,set_type:'warmup',set_number:1,reps:0,load_value:20,load_unit:'kg'}],
    latest_work_completions:[{set_uuid:'work',revision:4,set_type:'work',work_position:1,set_number:2,reps:12}],
  };
  h.click('advice','bench');
  assert.match(h.html(),/data-history-set-id="warm" data-revision="3">[^<]*热身组<br>\s*20 kg × 0 次/);
  assert.match(h.html(),/data-history-set-id="work" data-revision="4">[^<]*第 1 个工作组/);
  assert.equal(h.commands().length,0);
});

test('optional work start survives a lost receipt without submitting or erasing in-flight values', () => {
  const h = harness(), row = h.snapshot.session.exercises[0].sets[0];
  fillDraft(h);
  assert.match(h.html(), /data-action="start-set"/);
  h.click('start-set',row.set_uuid);
  const first = h.commands().at(-1);
  assert.equal(first.action, 'start_set');
  assert.equal(first.payload.instance_id, 'original-instance');
  assert.equal(first.payload.base_revision, 1);
  assert.equal(first.payload.set_id, row.set_uuid);
  assert.ok(Number.isFinite(Date.parse(first.payload.started_at)));
  assert.equal(first.payload.changes, undefined);
  h.click('start-set',row.set_uuid);
  assert.equal(h.commands().at(-1).id, first.id);
  h.click('retry');
  assert.equal(h.commands().at(-1).id, first.id);
  assert.equal(h.commands().at(-1).payload.started_at, first.payload.started_at);
  h.input('reps','9');
  Object.assign(row, {revision:2,completion_state:'in_progress',started_at:first.payload.started_at});
  // The acknowledgement snapshot is taken after the click. A frozen
  // snapshot would rewind the component's display clock at the receipt.
  h.snapshot.now = new Date(Date.parse(first.payload.started_at) + 1000).toISOString();
  h.acknowledge('start_set',row);
  assert.match(h.html(), /data-action="cancel-set-start"/);
  h.click('complete-set',row.set_uuid);
  const save = h.commands().at(-1);
  assert.equal(save.action,'save_set');
  assert.equal(save.payload.base_revision,2);
  assert.equal(save.payload.changes.rir,'0');
  assert.equal(save.payload.changes.reps,'9');
  assert.equal(save.payload.changes.started_at, undefined);
  assert.ok(Date.parse(save.payload.ended_at) >= Date.parse(first.payload.started_at));
});

test('returning to an existing exercise discards the uncommitted target', () => {
  const h = harness();
  h.snapshot.target_choices = {'group.hamstrings':'腘绳肌群'};
  h.openPicker();
  h.target('group.hamstrings');
  h.click('catalog-existing','original-instance');
  h.openPicker();
  h.click('catalog-select','new-action');
  assert.equal(h.commands().at(-1).payload.exercises[0].target_id, undefined);
  h.acknowledge('add_exercises');
  h.openPicker();
  h.target('group.hamstrings');
  h.click('catalog-select','original-action');
  assert.equal(h.commands().at(-1).payload.exercises[0].target_id, 'group.hamstrings');
});

test('the next check belongs to the selected work item even when an auxiliary lacks equipment', () => {
  const h = harness(), s = h.snapshot.session;
  const first = s.exercises[0], extra = exercise('auxiliary', 'auxiliary-action', 'aux-set');
  Object.assign(first.sets[0], {set_type: 'work', set_number: 1, completion_state: 'completed', reps: 9});
  s.session_status = 'completed';
  h.click('open-session', s.id);
  h.acknowledge('session');
  const task = () => h.html().match(/本场提示 · ([^<]+)/)[1];
  const original = task();
  assert.match(original, /original-action第 1 组/);
  extra.condition.missing_comparability_fields = ['equipment_instance_id'];
  s.exercises.push(extra);
  h.render();
  assert.equal(task(), original);
  first.condition.missing_comparability_fields = ['equipment_instance_id'];
  h.render();
  assert.match(task(), /original-action第 1 组.*器械/);
  first.sets[0].pain_flag = true;
  h.render();
  assert.match(task(), /original-action第 1 组.*限制/);
});

test('session deletion binds the child snapshot displayed before a remote change', () => {
  const h=harness();
  h.snapshot.session.child_digest='reviewed';
  h.render();
  h.click('delete-session');
  h.snapshot.session.child_digest='remote-edit';
  h.render();
  h.click('confirm-delete-session');
  assert.equal(h.commands().at(-1).payload.expected_children,'reviewed');
  h.acknowledge('delete_session',{},'error');
  assert.equal(h.state().deleteSession,undefined);
  h.click('delete-session');
  h.click('confirm-delete-session');
  assert.equal(h.commands().at(-1).payload.expected_children,'remote-edit');
});

test('historical correction preserves the entered execution clock and local drafts until saved', () => {
  const h=harness();
  h.snapshot.session.session_status='completed';
  h.snapshot.session.ended_at='2026-11-20T08:23:00+08:00';
  h.render();
  h.click('edit-completed','original-set');
  h.input('reps','9');
  const actual='2026-11-20T08:16:00+08:00';
  h.input('ended_at',actual);
  h.click('complete-set','original-set');
  const cmd=h.commands().at(-1);
  assert.equal(cmd.action,'save_set');
  assert.equal(cmd.payload.ended_at,actual);
  assert.equal(cmd.payload.changes.reps,'9');
  assert.equal(cmd.payload.correction,true);
  h.acknowledge('save_set',{},'error');
  assert.equal(h.state().drafts['session-1:original-set'].values.ended_at,actual);
});

test('history copy keeps the displayed source revision and needs confirmation for changed load meaning', () => {
  const h=harness();
  h.snapshot.session.exercises[0].condition.load_basis='dumbbells_total_kg';
  h.snapshot.session.exercises[0].append_anchor=['observed',4];
  h.snapshot.session.exercises[0].revision=1;
  h.click('history','original-instance');
  h.snapshot.history={instance_id:'original-instance',instance_revision:1,latest_session:{
    occurred_at:'2026-11-20T07:12:00+08:00',session_status:'completed'},
    records:[{set_uuid:'previous',revision:7,completion_state:'completed',load_value:20,
      set_type:'warmup',load_unit:'kg',reps:8,condition:{load_basis:'per_dumbbell_kg'},
      copy_proposal:{changes:['负荷口径'],converted:false,actual:{reps:8,set_type:'warmup'}}}]};
  h.acknowledge('history');
  const count=h.commands().length;
  h.click('copy-history','previous');
  assert.equal(h.commands().length,count);
  assert.match(h.html(),/重量留空/);
  assert.match(h.html(),/每只哑铃/);
  assert.match(h.html(),/哑铃合计/);
  h.click('confirm-copy','previous');
  const cmd=h.commands().at(-1);
  assert.equal(cmd.action,'copy_history');
  assert.equal(cmd.payload.confirm_conditions,true);
  assert.equal(cmd.payload.source_revision,7);
  assert.equal(cmd.payload.source_set_id,'previous');
  assert.deepEqual([...cmd.payload.append_anchor],['observed',4]);
});

test('in-session copy is revision bound', () => {
  const h=harness();
  h.snapshot.session.exercises[0].sets[0].revision=3;
  h.render();
  h.click('copy-row','original-set',{instance:'original-instance'});
  const cmd=h.commands().at(-1);
  assert.equal(cmd.payload.copy_from_set_id,'original-set');
  assert.equal(cmd.payload.source_revision,3);
});


test('closed-session conflict requires a reviewed feedback revision without discarding drafts', () => {
  const h=harness();
  h.click('open-finish');
  h.local('finish.session_rpe','9');
  h.local('finish.draft_policy','discard');
  h.click('confirm-end');
  Object.assign(h.snapshot.session,{session_status:'completed',revision:2,notes:'original',
    session_rpe:6,session_rpe_scale:'cr10',duration_seconds:1800});
  h.acknowledge('end_session',{},'conflicted');
  h.click('review-form-conflict','finish');
  h.acknowledge('session');
  assert.match(h.html(),/整场评分 6/);
  assert.match(h.html(),/original/);
  assert.match(h.html(),/value="9"/);
  h.click('rebase-form','finish');
  assert.match(h.html(),/确认更新反馈/);
  assert.match(h.html(),/value="30"/);
  h.click('confirm-end');
  const cmd=h.commands().at(-1);
  assert.equal(cmd.action,'revise_session_feedback');
  assert.equal(cmd.payload.base_revision,2);
  assert.equal(cmd.payload.session_rpe,'9');
  assert.equal(cmd.payload.duration_minutes,undefined);
  assert.equal(cmd.payload.discard_drafts,undefined);
  h.acknowledge('revise_session_feedback',{revision:3});
  assert.equal(h.state().view,'detail');
});

test('finish opened before an unsolicited close can still request a current review', () => {
  const h=harness();
  h.click('open-finish');
  h.local('finish.notes','mine');
  Object.assign(h.snapshot.session,{session_status:'completed',revision:2,notes:'theirs'});
  h.render();
  assert.match(h.html(),/核对最新训练信息/);
  assert.match(h.html(),/mine/);
});

test('a pending receipt survives repeated clicks and retry uses the exact same request', () => {
  const h=harness();
  fillDraft(h);
  h.click('complete-set','original-set');
  const first=h.commands().at(-1);
  assert.equal(first.action,'save_set');
  for(const [status,message] of [
    ['publication_pending','记录已保存，正在确认，请勿重复录入'],
    ['blocked','上次操作待确认，本次未执行'],
    ['unknown','暂时无法确认操作结果，请按原编号重试'],
  ]){
    h.render({id:first.id,action:first.action,status,message});
    assert.ok(h.html().includes(message));
    assert.match(h.html(),/data-action="retry"/);
    assertDraft(h);
    const count=h.commands().length;
    h.click('complete-set','original-set');
    assert.equal(h.commands().length,count);
    h.click('retry');
    const retry=h.commands().at(-1);
    assert.equal(first.id,retry.id);
    assert.deepEqual(first.payload,retry.payload);
  }
  h.acknowledge('save_set',{set_uuid:'original-set',revision:2});
  assert.equal(h.state().pending,null);
});

test('reactivating a physical file only recovers input, never a pending command', () => {
  const h = harness('file-1');
  fillDraft(h);
  h.click('complete-set', 'original-set');
  const command = h.commands().at(-1);
  assert.equal(command.action, 'save_set');
  h.snapshot.db_scope = 'activation-2';
  h.snapshot.draft_scope = 'file-2';
  h.render();
  assert.equal(h.state().drafts['session-1:original-set']?.dirty, undefined);
  assert.equal(h.state().pending, null);
  h.snapshot.db_scope = 'activation-3';
  h.snapshot.draft_scope = 'file-1';
  h.render();
  assertDraft(h);
  assert.equal(h.state().pending, null);
  assert.equal(h.state().unverified.id, command.id);
  assert.equal(h.state().unverified.db_scope, 'synthetic-picker');
  assert.match(h.html(), /未自动重发/);
  assert.equal(h.commands().length, 1);
});

test('training note and end feedback keep distinct contents including explicit clears', () => {
  for (const [notes,feedback] of [['','finished'],['training',''],['training','finished']]) {
    const h=harness();
    Object.assign(h.snapshot.session,{notes,feedback:{notes:feedback},child_digest:'at-review'});
    h.render();
    h.click('notes');
    assert.match(h.html(),new RegExp('aria-label="训练备注">'+notes+'</textarea>'));
    h.local('notes','');
    h.click('save-notes');
    assert.deepEqual(Object.keys(h.commands().at(-1).payload.changes),['notes']);
    Object.assign(h.snapshot.session,{notes:'',revision:2});
    h.acknowledge('update_session',{revision:2});
    h.click('open-finish');
    assert.match(h.html(),new RegExp('aria-label="结束反馈"[^>]*>'+feedback+'</textarea>'));
    h.local('finish.notes','');
    h.click('confirm-end');
    const cmd=h.commands().at(-1);
    assert.equal(cmd.action,'end_session');
    assert.equal(cmd.payload.notes,'');
    assert.equal(cmd.payload.expected_children,'at-review');
  }
});

test('returning after navigation never waits for the departed frame, but a write still needs its receipt', () => {
  for (const [action, command] of [['health-overview', 'workspace'], ['management', 'legacy'],
                                   ['complete-set', 'save_set']]) {
    const h = harness();
    fillDraft(h);
    h.click(action, 'original-set');
    const sent = h.commands().at(-1);
    assert.equal(sent.action, command);
    const scope = h.snapshot.db_scope;
    h.snapshot.db_scope = 'unrelated';
    h.render();
    h.snapshot.db_scope = scope;
    h.render();
    assertDraft(h);
    if (command === 'save_set') {
      assert.equal(h.state().pending.command.id, sent.id);
      h.click('open-session', 'session-1');
      assert.equal(h.commands().length, 1);
      h.click('retry');
      assert.equal(h.commands().at(-1).id, sent.id);
    } else {
      h.click('open-session', 'session-1');
      assert.deepEqual(h.commands().map(c => c.action), [command, 'session']);
      h.acknowledge('session', h.snapshot.session);
      assert.equal(h.state().pending, null);
    }
  }
});


test('all desktop append commands retain the displayed tail through delivery', () => {
  for(const action of ['add-set','copy-last','copy-row']){
    const h=harness();
    h.snapshot.session.exercises[0].append_anchor=['original-set',2];
    h.render();
    h.click(action,action==='copy-row'?'original-set':'original-instance',{instance:'original-instance'});
    const cmd=h.commands().at(-1);
    assert.equal(cmd.action,'add_set');
    assert.deepEqual([...cmd.payload.append_anchor],['original-set',2]);
  }
});

test('opening a calendar, active or source row preserves its identity across DOM string conversion', () => {
  for (const action of ['open-session','continue-copy-active','open-copy-source']) {
    for (const session_uuid of ['002','other',null]) {
      const h=harness();
      const target={id:2,session_uuid};
      h.snapshot.session.id=1;
      h.snapshot.session.session_uuid='2';
      h.snapshot.calendar=[target];
      h.snapshot.active_sessions=[target];
      h.snapshot.session.plan_snapshot={copy_source:{session_id:2,session_uuid}};
      h.render();
      h.click(action,'2');
      assert.equal(h.commands().at(-1).payload.session_id,session_uuid??2);
    }
  }
});
