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

/** What keeps a report from being complete, one line each, in words. */
export function unfinished(report) {
  const { attack } = report;
  const where = (list) => [...new Set(list.map((e) => e.where).filter(Boolean))].join(', ');
  const at = (list) => (where(list) ? ` (in ${where(list)})` : '');
  const stuck = report.not_deletable.filter((n) => !n.harmless);
  const failed = (report.found ?? []).filter((f) => stateFor(f.action) === 'failed').length;
  const missing = report.datapacks_missing ?? [];
  return [
    stuck.length && `${plural(stuck.length, 'thing')} could not be deleted: ${[...new Set(stuck.map((n) => n.what))].join('; ')}.`,
    !stuck.length && failed && `${plural(failed, 'record')} could not be removed.`,
    attack.recovered.length && `The attacker still found them: ${plural(attack.recovered.length, 'hit')}${at(attack.recovered)}.`,
    attack.suspected_copies.length && `${plural(attack.suspected_copies.length, 'possible copy', 'possible copies')} of their words${at(attack.suspected_copies)}.`,
    attack.weak.length && `${plural(attack.weak.length, 'faint trace')}${at(attack.weak)}.`,
    report.needs_review.length && `${plural(report.needs_review.length, 'record')} waiting for a person.`,
    missing.length && `${plural(missing.length, 'datapack')} Meko no longer has, so it was not checked.`,
  ].filter(Boolean);
}

/** What the attacker agent did and what came of it. Its count takes in reads of stored records, not only searches. */
export function attackSentence({ probes, recovered, suspected_copies: copies, weak }) {
  const did = `The attacker agent ran ${plural(probes, 'check')}: searches for their name, phone and email, and reads of what is still stored.`;
  const doubts = [copies.length && plural(copies.length, 'possible copy', 'possible copies'), weak.length && plural(weak.length, 'faint trace')].filter(Boolean).join(' and ');
  if (recovered.length) return `${did} ${plural(recovered.length, 'hit')} still led to them.${doubts ? ` Also turned up: ${doubts}.` : ''}`;
  return doubts ? `${did} Nothing named them outright, but ${doubts} turned up.` : `${did} None brought them back.`;
}

/** A kept lesson that the report still asks a person about is not settled yet. */
export const isPending = (report, id) => !!report.attack && openItems(report).some((e) => e.id === id);

/** What the wash did, from the report. already: drafts whose key an earlier erasure had destroyed. */
export function washStory(report, already = new Set()) {
  const of = (state) => report.found.filter((f) => stateFor(f.action) === state);
  const lessons = (action) => report.lessons.filter((l) => l.action === action);
  const sealed = of('sealed').filter((f) => !already.has(f.id)).length;
  const before = of('sealed').length - sealed;
  const deleted = of('washed').length;
  const failed = of('failed').length;
  const stays = lessons('kept');
  const kept = stays.find((l) => isPending(report, l.id)) ?? stays[0];
  const rewritten = lessons('rewritten').length;
  return [
    `${plural(deleted, 'record')} deleted from Meko.`,
    sealed && `${plural(sealed, 'draft')} could not be deleted there, so ${sealed === 1 ? 'its key was' : 'their keys were'} destroyed.`,
    before && `${plural(before, 'draft')} had already lost ${before === 1 ? 'its key' : 'their keys'} in an earlier erasure.`,
    kept &&
      (isPending(report, kept.id)
        ? `A campaign lesson stays for now: ${kept.other_contributors} other people are in it, but a person will check it.`
        : `A campaign lesson stays: ${kept.other_contributors} other people are in it, and it names no one.`),
    ...lessons('deleted').map((l) =>
      l.other_contributors < l.k
        ? `A shared lesson is deleted too: without this person only ${l.other_contributors} stand behind it, fewer than the ${l.k} needed to keep it.`
        : 'A shared lesson is deleted too: it could not be kept without this person’s part in it.',
    ),
    rewritten && `${plural(rewritten, 'lesson')} rewritten from other people’s notes.`,
    failed && `${plural(failed, 'record')} could not be removed.`,
  ].filter(Boolean).join(' ');
}

export const sum = (list, key) => list.reduce((total, entry) => total + entry[key], 0);

const TOKEN = /\[(s_[0-9a-f]+):([a-z_]+)\]/g;

/** Stored text cut into plain stretches and stand-in tokens, so that tokens can be drawn as what they are.
 * glue: no space before it in the original. */
export function pieces(text) {
  const out = [];
  let at = 0;
  for (const m of String(text).matchAll(TOKEN)) {
    if (m.index > at) out.push({ text: text.slice(at, m.index), glue: true });
    out.push({ token: m[0], subject: m[1], kind: m[2], glue: m.index === 0 || !/\s/.test(text[m.index - 1]) });
    at = m.index + m[0].length;
  }
  if (at < String(text).length) out.push({ text: text.slice(at), glue: at > 0 });
  return out;
}

/** The records of ids in the order a thread runs: each after what it was made from. */
export function lineageOrder(items, ids) {
  const byId = new Map(items.map((i) => [i.id, i]));
  const wanted = new Set(ids);
  const out = [];
  const seen = new Set();
  const follow = (id) => {
    if (seen.has(id) || !wanted.has(id)) return;
    // Everything it was made from comes first.
    seen.add(id);
    byId.get(id)?.parents.forEach(follow);
    out.push(id);
    ids.filter((child) => byId.get(child)?.parents.includes(id)).forEach(follow);
  };
  ids.forEach(follow);
  return out;
}

/** A token, shortened to fit a print: [s_b1c3…:name]. */
export const chipLabel = (token) => token.replace(/\[s_([0-9a-f]{4})[0-9a-f]*:/, '[s_$1…:');

/** Who is in the room, in words: names, and how many have been erased. */
export function roster(people) {
  const names = people.map((p) => p.name).filter(Boolean);
  const gone = people.length - names.length;
  if (gone) names.push(`${['one', 'two', 'three', 'four'][gone - 1] ?? gone} erased customer${gone > 1 ? 's' : ''}`);
  return names.join(', ');
}

export const shortId = (id) => id.replaceAll('-', '').slice(0, 6);

export function plural(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}
