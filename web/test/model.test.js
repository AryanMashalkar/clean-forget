import assert from 'node:assert/strict';
import test from 'node:test';
import { Clock } from '../src/clock.js';
import { layout } from '../src/layout.js';
import { emptyModel, lines, openItems, rawNameCount, setStates, stateFor, threads, withHall } from '../src/model.js';

const item = (id, about, extra = {}) => ({ id, about, parents: [], store: 'memory', stored: '[s_a:name] likes mornings', shown: 'Asha likes mornings', created: id, ...extra });
const hall = (items, people = [{ subject_id: 's_a', status: 'active', name: 'Asha Verma', phone: '9812345678' }]) => ({ items, people });

test('a washed print stays on the line after the backend no longer returns it', () => {
  const before = withHall(emptyModel(), hall([item('a', ['s_a']), item('b', ['s_a'])]));
  const washed = setStates(before, new Map([['a', { state: 'washed' }]]));
  const after = withHall(washed, hall([item('b', ['s_a'])], [{ subject_id: 's_a', status: 'erased' }]));
  assert.deepEqual(after.items.map((i) => [i.id, i.state]), [['a', 'washed'], ['b', 'hung']]);
  assert.equal(after.people[0].name, null, 'an erased name is not remembered for display');
});

test('a print that was not washed disappears with its record', () => {
  const before = withHall(emptyModel(), hall([item('a', ['s_a'])]));
  assert.equal(withHall(before, hall([])).items.length, 0);
});

test('each backend action has one state, and an unknown one is shown as a failure', () => {
  assert.deepEqual(['deleted', 'rewritten', 'shredded (encrypted)', 'kept (lesson)', 'not deletable', 'not verified: datapack gone'].map(stateFor), ['washed', 'washed', 'sealed', 'kept', 'failed', 'failed']);
});

test('lines, threads and raw names come from the items', () => {
  const model = withHall(emptyModel(), hall([item('a', ['s_a']), item('b', ['s_a', 's_b'], { parents: ['a', 'gone'] }), item('c', [], { stored: 'Asha Verma rang' })]));
  assert.deepEqual(lines(model).map((l) => [l.key, l.items.map((i) => i.id)]), [['s_a', ['a']], ['team', ['b', 'c']]]);
  assert.deepEqual(threads(model).map((t) => [t.from.id, t.to.id]), [['a', 'b']]);
  assert.equal(rawNameCount(model), 1);
});

test('open review items are those with an id, from all three lists', () => {
  const report = { needs_review: [{ id: 'a' }], attack: { suspected_copies: [{ where: 'memory_search' }], weak: [{ id: 'b' }] } };
  assert.deepEqual(openItems(report).map((e) => e.id), ['a', 'b']);
});

test('every print gets its own place, on a wide screen and on a phone', () => {
  const people = ['s_a', 's_b', 's_c', 's_d'].map((id) => ({ subject_id: id, status: 'active', name: id }));
  const items = people.flatMap((p, n) => [...Array(n ? 2 : 5)].map((_, i) => item(`${p.subject_id}${i}`, [p.subject_id])));
  for (const portrait of [false, true]) {
    const { prints, bounds } = layout(withHall(emptyModel(), hall(items, people)), portrait);
    assert.equal(prints.size, items.length);
    assert.equal(new Set([...prints.values()].map(String)).size, items.length);
    for (const [x, y] of prints.values()) assert.ok(x > bounds.min[0] && x < bounds.max[0] && y <= bounds.max[1] && y >= 1.9);
  }
});

test('the clock pauses, and rushing finishes everything in flight', async () => {
  const clock = new Clock();
  let value = 0;
  let done = false;
  const tween = clock.tween(10, (v) => (value = v)).then(() => (done = true));
  clock.update(1);
  clock.paused = true;
  clock.update(20);
  assert.ok(value < 0.5 && !done);
  clock.rush(true);
  await tween;
  assert.ok(value === 1 && done);
  await clock.wait(100);
});
