// The film: nine scenes. Each asks the backend once (act), then shows what came back (play).
import { chime, knock } from './sound.js';
import { firstName, kindOf, openItems, plural, rawNameCount, setStates, shortId, stateFor, sum, withHall } from './model.js';

const WISHES = ['a morning call', 'a WhatsApp discount', 'the premium renewal', 'a festival email'];
const QUESTION = 'who prefers mornings, discounts or renewal?';
const UNNAMED = 'Follow-up: ring before ten and send the renewal reminder early.';
const JOTTING = 'One customer on the third floor asked us not to ring after lunch.';

const person = (ctx) => ctx.model.people.find((p) => p.subject_id === ctx.subject);
const rowIds = (ctx) => ctx.model.items.filter((i) => i.about.length === 1 && i.about[0] === ctx.subject).map((i) => i.id);
const teamIds = (ctx) => ctx.model.items.filter((i) => i.about.length !== 1).map((i) => i.id);
const calls = (n) => plural(n, 'record');
/** The backend's reason for a review, as the end of a sentence. */
const because = (why, first) => (why ? `it ${/^(written|made|not )/.test(why) ? 'was ' : ''}${why}` : `it may still be about ${first}`);

async function probe(ctx, key) {
  const who = ctx.memo[`who:${ctx.subject}`];
  return ctx.once(`${key}:${ctx.subject}`, async () => (await ctx.api('/demo/probe', { subject_id: ctx.subject, terms: [who.name, who.phone, who.email] })).probes);
}

export const scenes = [
  {
    name: 'Room',
    dwell: 5,
    async play(ctx) {
      const hall = ctx.data.Notes ? { ...ctx.hall, items: ctx.hall.items.filter((i) => i.role === 'brand') } : ctx.hall;
      ctx.apply({ ...withHall(ctx.emptyModel(), hall), target: null, safelight: false, hot: [], marks: [] });
      await ctx.view.shot({ kind: 'low' }, 0);
      ctx.ui.caption('Four customers, one shared memory.', 'A team of AI agents markets to these people. Each line in this room holds what the team remembers about one of them. All four are invented for this demo.');
      await ctx.view.shot({ kind: 'overview' }, 5);
    },
  },
  {
    name: 'Notes',
    dwell: 7,
    async act(ctx) {
      ctx.ui.caption('The research agent is writing up its calls…', 'Each note is being sent to the backend now.');
      const people = ctx.hall.people;
      for (const [i, p] of people.entries()) {
        const text = `${p.name} (phone ${p.phone}) asked for ${WISHES[i]} in the mornings.`;
        const conversation = await ctx.once(`talk:${p.subject_id}`, async () =>
          (await ctx.api('/conversations', {
            subjects: [p.subject_id],
            title: 'customer call',
            turns: [{ input: text, output: 'Noted for the campaign.', reasoning: 'A stated preference shapes future outreach.', plan: ['Read the call note.', 'Save the preference.'] }],
          })).id,
        );
        const memory = await ctx.once(`note:${p.subject_id}`, async () => (await ctx.api('/memories', { text, subjects: [p.subject_id], parents: [conversation] })).id);
        if (i === 0) {
          await ctx.once(`field:${p.subject_id}`, () => ctx.api('/knowledge', { text: `Field visit: ${p.name} shops on weekends.`, subjects: [p.subject_id] }));
          await ctx.once(`unnamed:${p.subject_id}`, () => ctx.api('/memories', { text: UNNAMED, agent: 'copy', parents: [memory] }));
        }
        ctx.hall = await ctx.api('/demo/hall');
        ctx.apply({ ...withHall(ctx.model, ctx.hall) }, { animate: true });
      }
      await ctx.once(`jotting:${people[0].subject_id}`, () => ctx.api('/memories', { text: JOTTING }));
      ctx.hall = await ctx.api('/demo/hall');
      return ctx.hall;
    },
    async play(ctx, hall) {
      ctx.apply(withHall(ctx.model, hall), { animate: true });
      ctx.view.shot({ kind: 'overview' });
      const raw = rawNameCount(ctx.model);
      ctx.ui.caption(
        'The research agent writes down every call.',
        'Before a note reaches Meko, the team’s shared memory, names and phone numbers are swapped for stand-in tokens.',
        [`${calls(ctx.model.items.length)} in Meko now`, `${raw} of them hold a raw name, phone or email`],
      );
      await ctx.clock.wait(5);
      const who = person(ctx);
      ctx.ui.caption(`This is ${who.name}’s line.`, 'A call note, a memory, a field note, and a follow-up that never says who it is about. The thread remembers that it came from them.');
      await ctx.view.shot({ kind: 'ids', ids: rowIds(ctx) });
    },
  },
  {
    name: 'Campaign',
    dwell: 7,
    async act(ctx) {
      ctx.ui.caption('Two more agents build a campaign…', 'Segmentation picks the notes, copy writes from them.');
      const result = await ctx.once('campaign', () => ctx.api('/campaigns', { question: QUESTION }));
      ctx.hall = await ctx.api('/demo/hall');
      return { result, hall: ctx.hall };
    },
    async play(ctx, { result, hall }) {
      ctx.apply(withHall(ctx.model, hall), { animate: true });
      ctx.view.shot({ kind: 'overview' });
      const draft = ctx.model.items.find((i) => i.id === result.artifact);
      ctx.ui.caption(
        'The team builds a campaign from those notes.',
        'One agent picks who to reach; another writes a lesson and a message. Every thread records what was made from what.',
        [`${plural(result.sources, 'note')} used`, draft?.stored.startsWith('CFENC1:') ? 'The draft is stored encrypted, under its own key' : 'Draft stored'],
      );
      await ctx.clock.wait(4.5);
      await ctx.view.shot({ kind: 'ids', ids: teamIds(ctx), side: -0.18 });
    },
  },
  {
    name: 'Request',
    dwell: 6,
    async act(ctx) {
      // Kept in this page only, so that the attack can be replayed after the backend has forgotten them.
      ctx.memo[`who:${ctx.subject}`] ??= { ...person(ctx) };
      return probe(ctx, 'before');
    },
    async play(ctx, probes) {
      const who = ctx.memo[`who:${ctx.subject}`];
      knock();
      ctx.apply({ ...ctx.model, target: ctx.subject, safelight: true, hot: [], marks: [who.name, who.phone, who.email] }, { animate: true });
      ctx.ui.caption(`${who.name} asks to be forgotten.`, '“Delete what you know about me.” India’s DPDP Act and Europe’s GDPR both give people that right.');
      await ctx.view.shot({ kind: 'ids', ids: rowIds(ctx) }, 2.4);
      await ctx.clock.wait(1.5);
      const leading = sum(probes, 'leading');
      ctx.ui.addFact(`Asked for their name, phone and email just now: ${plural(leading, 'answer')} still lead to them`);
      await ctx.view.volley(probes.map((p) => p.term), rowIds(ctx));
    },
  },
  {
    name: 'Find',
    dwell: 6,
    async act(ctx) {
      const who = ctx.memo[`who:${ctx.subject}`];
      ctx.ui.caption('The eraser goes looking.', 'It is reading every store Meko has, following the tokens and the threads. Then it deletes, and attacks its own work.');
      ctx.view.busy(true);
      try {
        const report = await ctx.once(`erasure:${ctx.subject}`, () => ctx.api('/erasures', { subject_id: ctx.subject }));
        ctx.hall = await ctx.api('/demo/hall');
        return { report, hall: ctx.hall };
      } finally {
        ctx.view.busy(false);
      }
    },
    async play(ctx, { report }) {
      const ids = report.found.map((f) => f.id);
      const shown = ids.filter((id) => ctx.model.items.some((i) => i.id === id));
      ctx.ui.caption(`Every trace of ${firstName(ctx.memo[`who:${ctx.subject}`].name)}, one thread at a time.`, 'Including what was made from their notes without ever naming them.');
      ctx.view.shot({ kind: 'ids', ids: shown, side: -0.12 }, 2.4);
      await ctx.clock.wait(1.2);
      const order = [...report.found].sort((a, b) => shown.indexOf(a.id) - shown.indexOf(b.id));
      for (const entry of order) {
        const item = ctx.model.items.find((i) => i.id === entry.id);
        if (!item) continue;
        // A phone is too narrow to read the whole room: the camera goes to each find in turn.
        if (ctx.view.portrait) ctx.view.shot({ kind: 'ids', ids: [entry.id] }, 0.8);
        ctx.apply({ ...ctx.model, hot: [...ctx.model.hot, entry.id] }, { animate: true });
        ctx.ui.addFact(`${kindOf(item)} ${shortId(entry.id)}: found by ${entry.found_by.join(' + ')}`);
        await ctx.clock.wait(0.85);
      }
      const readers = [...new Set(report.exposure.map((e) => e.agent))];
      ctx.ui.addFact(`${plural(report.found.length, 'trace')} in all${readers.length ? `, already read by the ${readers.join(' and ')} agent${readers.length > 1 ? 's' : ''}` : ''}`);
    },
  },
  {
    name: 'Wash',
    dwell: 8,
    async play(ctx) {
      const { report, hall } = ctx.data.Find;
      const states = new Map(report.found.map((f) => [f.id, { state: stateFor(f.action), by: f.found_by }]));
      const washedIds = [...states.keys()];
      const deleted = report.found.filter((f) => stateFor(f.action) === 'washed');
      const sealed = report.found.filter((f) => stateFor(f.action) === 'sealed').length;
      const kept = report.lessons.filter((l) => l.action === 'kept');
      const rewritten = report.lessons.filter((l) => l.action === 'rewritten').length;
      const failed = report.found.filter((f) => stateFor(f.action) === 'failed');
      ctx.ui.caption('Washed out.', 'What can be deleted is deleted. What Meko cannot delete loses its key, and is unreadable from then on.');
      const changing = washedIds.filter((id) => ctx.model.items.some((i) => i.id === id && stateFor(report.found.find((f) => f.id === id).action) !== 'kept'));
      await ctx.view.shot({ kind: 'basin', count: changing.length }, 2.2);
      const next = withHall(setStates(ctx.model, states), hall);
      await ctx.apply({ ...next, hot: next.hot.filter((id) => states.get(id)?.state !== 'washed') }, { animate: true });
      const gone = deleted.filter((f) => !hall.items.some((i) => i.id === f.id)).length;
      const story = [
        `${plural(deleted.length, 'record')} deleted from Meko.`,
        sealed && `${plural(sealed, 'draft')} could not be deleted there, so its key was destroyed.`,
        kept.length && `A campaign lesson stays: ${kept[0].other_contributors} other people are in it, and it names no one.`,
        rewritten && `${plural(rewritten, 'lesson')} rewritten from other people’s notes.`,
        failed.length && `${plural(failed.length, 'record')} could not be removed.`,
      ];
      ctx.ui.caption(failed.length || gone !== deleted.length ? 'Washed, but not all of it.' : 'Washed out.', story.filter(Boolean).join(' '), [`Storage read again: ${gone} of ${deleted.length} deleted records are gone`]);
      await ctx.view.shot({ kind: 'ids', ids: washedIds.filter((id) => ctx.model.items.some((i) => i.id === id)), side: 0.2 }, 2.4);
    },
  },
  {
    name: 'Attack',
    dwell: 8,
    async act(ctx) {
      ctx.ui.caption('The attacker tries to get them back…', 'Searching for the erased person, just as before.');
      return probe(ctx, 'after');
    },
    async play(ctx, probes) {
      const { report } = ctx.data.Find;
      const before = sum(ctx.data.Request, 'leading');
      const leading = sum(probes, 'leading');
      const ids = rowIds(ctx);
      ctx.ui.caption('Then it tries to get them back.', `The attacker agent made ${report.attack.probes} probes with their name, phone and email. ${report.attack.recovered.length ? `${report.attack.recovered.length} kinds of hit came back.` : 'None brought them back.'}`);
      await ctx.view.shot({ kind: 'ids', ids, side: -0.3 }, 2);
      const who = ctx.memo[`who:${ctx.subject}`];
      const flight = ctx.view.volley(probes.map((p) => p.term), ids);
      for (const term of [who.name, who.phone, who.email]) {
        const mine = probes.filter((p) => p.term === term);
        ctx.ui.addFact(`“${term}”: ${sum(mine, 'answers')} answers, ${sum(mine, 'leading')} lead to them`);
        await ctx.clock.wait(1.1);
      }
      await flight;
      ctx.ui.addFact(`Asked again just now: ${leading} answers lead to them. Before the erasure: ${before}`);
    },
  },
  {
    name: 'Review',
    dwell: 4,
    async play(ctx) {
      const found = ctx.data.Find;
      const first = firstName(ctx.memo[`who:${ctx.subject}`].name);
      const decisions = (ctx.memo[`decisions:${ctx.subject}`] ??= { report: found.report, made: {} });
      let { report } = decisions;
      const waiting = () => openItems(report).filter((e) => !decisions.made[e.id]);
      if (!openItems(found.report).length) {
        ctx.ui.caption('Nothing is left for a person to decide.', `The backend reports: ${report.status}.`);
        await ctx.view.shot({ kind: 'overview' });
        return;
      }
      const after = (id, decision) => (decision === 'delete' ? 'washed' : ctx.model.items.find((i) => i.id === id)?.lesson ? 'kept' : 'hung');
      // Waiting items are stamped; on a replay, those already decided show the decision.
      const stamps = [
        ...waiting().map((e) => [e.id, { state: 'review' }]),
        ...Object.entries(decisions.made).map(([id, decision]) => [id, { state: after(id, decision) }]),
      ];
      ctx.apply(setStates(ctx.model, new Map(stamps)), { animate: true });
      let asked = 0;
      while (waiting().length) {
        const entry = waiting()[0];
        const item = ctx.model.items.find((i) => i.id === entry.id);
        ctx.ui.caption(
          asked++ ? 'And one more.' : 'Some things a machine should not decide.',
          `The backend kept this ${item ? kindOf(item).toLowerCase() : 'record'} back because ${because(entry.why, first)}. Read it, then choose.`,
        );
        if (item) await ctx.view.shot({ kind: 'ids', ids: [entry.id] }, 2);
        const decision = await ctx.ui.ask(item?.shown ?? entry.id, [
          { label: `Keep it: not about ${first}`, value: 'keep', primary: true },
          { label: 'Delete it', value: 'delete' },
        ]);
        if (!decision) return; // left undecided: the report stays needs_review, and says so
        report = await ctx.attempt(() => ctx.api(`/erasures/${ctx.subject}/review`, { item_id: entry.id, decision }));
        if (!report) return;
        decisions.made[entry.id] = decision;
        decisions.report = report;
        ctx.hall = await ctx.attempt(() => ctx.api('/demo/hall')) ?? ctx.hall;
        const next = setStates(ctx.model, new Map([[entry.id, { state: after(entry.id, decision) }]]));
        await ctx.apply(withHall(next, ctx.hall), { animate: true });
      }
      ctx.ui.caption('Decided.', `A new report saying so has been added to the chain. The backend now reports: ${report.status}.`);
      await ctx.view.shot({ kind: 'overview' });
    },
  },
  {
    name: 'Report',
    dwell: 0,
    async act(ctx) {
      return ctx.api(`/erasures/${ctx.subject}`);
    },
    async play(ctx, report) {
      const complete = report.status === 'complete';
      ctx.apply({ ...ctx.model, safelight: false, hot: ctx.model.hot }, { animate: true });
      ctx.ui.caption(
        complete ? 'The report develops.' : 'The report says what is still open.',
        complete ? 'Sealed into a chain: change one letter of an old report and the check fails. Someone who can rewrite the whole database could redo the chain, so publish the latest seal elsewhere.' : 'It is not marked complete while anything is waiting.',
      );
      ctx.showReport(report);
      chime();
      await ctx.view.shot(ctx.view.portrait && rowIds(ctx).length ? { kind: 'ids', ids: rowIds(ctx) } : { kind: 'overview' }, 3);
    },
  },
];
