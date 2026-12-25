// What the room shows, derived only from backend replies. No DOM, no three.js.

export const KIND = {
  memory: 'Memory',
  promoted: 'Shared lesson',
  conversation: 'Call note',
  knowledge: 'Field note',
  artifact: 'Campaign draft',
};

export function kindOf(item) {
  if (item.role === 'brand') return 'Brand voice';
  if (item.store === 'conversation' && item.agent === 'segmentation') return 'Segment choice';
  if (item.lesson) return item.store === 'promoted' ? 'Shared lesson' : 'Lesson';
  return KIND[item.store] ?? item.store;
}

export const emptyModel = () => ({ people: [], items: [], target: null, safelight: false });

export const personName = (model, id) => model.people.find((p) => p.subject_id === id)?.name ?? null;

export const firstName = (name) => (name ?? 'this person').split(' ')[0];

/** A hall reply becomes prints. Anything the view already knew about an item (its state) is kept. */
export function withHall(model, hall) {
  const before = new Map(model.items.map((i) => [i.id, i]));
  const names = new Map(model.people.map((p) => [p.subject_id, p.name]));
  const items = hall.items.map((item) => {
    const old = before.get(item.id);
    return { ...item, state: old?.state ?? (item.shredded ? 'sealed' : 'hung'), by: old?.by };
  });
  // Washed sheets are gone from storage but stay on the line, blank, where they were.
  const here = new Set(items.map((i) => i.id));
  for (const old of model.items) if (!here.has(old.id) && old.state === 'washed') items.push(old);
  items.sort((a, b) => (a.created < b.created ? -1 : a.created > b.created ? 1 : a.id < b.id ? -1 : 1));
  // A name the backend can no longer reveal is shown as erased, not remembered by the page.
  const people = hall.people.map((p) => ({ ...p, name: p.name ?? null, was: p.name ?? names.get(p.subject_id) ?? null }));
  return { ...model, people, items };
}

/** The backend's word for what it did to one record, as a print state. */
export function stateFor(action) {
  if (action === 'deleted' || action === 'rewritten') return 'washed';
  if (action === 'shredded (encrypted)') return 'sealed';
  if (action === 'kept (lesson)') return 'kept';
  return 'failed';
}

export function setStates(model, states) {
  return { ...model, items: model.items.map((i) => (states.has(i.id) ? { ...i, ...states.get(i.id) } : i)) };
}

/** Which line a print hangs on: one person's, or the team's shared line. */
export const lineOf = (item) => (item.about.length === 1 ? item.about[0] : 'team');

export function lines(model) {
  const all = [...model.people.map((p) => p.subject_id), 'team'];
  return all.map((key) => ({ key, items: model.items.filter((i) => lineOf(i) === key || (key === 'team' && !all.includes(lineOf(i)))) }));
}

export function threads(model) {
  const byId = new Map(model.items.map((i) => [i.id, i]));
  return model.items.flatMap((child) =>
    child.parents.filter((p) => byId.has(p)).map((p) => ({ from: byId.get(p), to: child })),
  );
}

/** Ids of everything about one person, directly or through what it was made from. */
export const traceIds = (model, subject) => model.items.filter((i) => i.about.includes(subject)).map((i) => i.id);

export function rawNameCount(model) {
  const needles = model.people.flatMap((p) => [p.name, p.phone, p.email]).filter(Boolean).map((v) => v.toLowerCase());
  return model.items.filter((i) => needles.some((n) => i.stored.toLowerCase().includes(n))).length;
}

/** Everything a report still wants a person to look at. */
export const openItems = (report) => [...report.needs_review, ...report.attack.suspected_copies, ...report.attack.weak].filter((e) => e.id);

export const sum = (list, key) => list.reduce((total, entry) => total + entry[key], 0);

export const shortId = (id) => id.replaceAll('-', '').slice(0, 6);

export function plural(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}
