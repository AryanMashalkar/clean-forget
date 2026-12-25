// The film: nine scenes. Each asks the backend once (act), then shows what came back (play).
import { chime, knock } from './sound.js';
import { attackSentence, firstName, isPending, kindOf, lineageOrder, openItems, pieces, plural, rawNameCount, setStates, shortId, stateFor, sum, unfinished, washStory, withHall } from './model.js';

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
    dwell: 1,
    async play(ctx) {
      const hall = ctx.data.Notes ? { ...ctx.hall, items: ctx.hall.items.filter((i) => i.role === 'brand') } : ctx.hall;
      ctx.apply({ ...withHall(ctx.emptyModel(), hall), target: null, safelight: false, hot: [], marks: [] });
      await ctx.view.shot({ kind: 'low' }, 0);
      ctx.ui.caption('Four customers, one shared memory.', 'A team of AI agents markets to these people. Each line in this room is for what the team will remember about one of them. All four are invented for this demo.');
      await ctx.view.shot({ kind: 'overview' }, 3.5);
    },
  },
  {
    name: 'Notes',
    dwell: 2,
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
        'Before a note reaches Meko, the team’s shared memory, names and phone numbers are swapped for stand-in tokens. Each print shows the note as Meko holds it.',
        [`${calls(ctx.model.items.length)} in Meko now`, `${raw} of them hold a raw name, phone or email`],
      );
      await ctx.clock.wait(3.5);
      const who = person(ctx);
      // Near enough to read the tokens: the call note and the memory made from it.
      const close = ctx.model.items.filter((i) => rowIds(ctx).includes(i.id) && pieces(i.stored).some((p) => p.token)).map((i) => i.id).slice(0, 2);
      ctx.ui.caption(`This is ${who.name}’s line.`, 'Where the name and phone number were, Meko has only tokens. (The name tags are this demo’s roster, read from the vault.)');
      await ctx.view.shot({ kind: 'ids', ids: close.length ? close : rowIds(ctx) }, 2);
      await ctx.clock.wait(1.4);
      ctx.ui.caption('The reader’s view.', 'An agent allowed to read gets the values back: the vault turns each token into what it stands for. Meko itself does not change.');
      await ctx.lens('reader');
      await ctx.clock.wait(2.8);
      // The words go back with the picture, unless the viewer has chosen to stay in the reader's view.
      if (ctx.userLens !== 'reader') ctx.ui.caption('As Meko holds it.', 'The prints are back to stand-in tokens.');
      await ctx.lens(ctx.userLens);
    },
  },
  {
    name: 'Campaign',
    dwell: 3,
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
      // With no language model connected the backend follows fixed rules, and the caption must say so.
      const offline = hall.llm === 'offline';
      ctx.ui.caption(
        'The team builds a campaign from those notes.',
        offline
          ? 'No language model is connected in this run, so fixed rules stand in for it: every note is picked, and the lesson and message are assembled from them. Every thread records what was made from what.'
          : 'One agent picks who to reach; another writes a lesson and a message. Every thread records what was made from what.',
        [`${plural(result.sources, 'note')} used`, draft?.stored.startsWith('CFENC1:') ? 'The draft is stored encrypted, under its own key' : 'Draft stored'],
      );
      await ctx.clock.wait(2.5);
      await ctx.view.shot({ kind: 'ids', ids: teamIds(ctx), side: -0.34 });
    },
  },
  {
    name: 'Request',
    dwell: 2,
    async act(ctx) {
      // Kept in this page only, so that the attack can be replayed after the backend has forgotten them.
      ctx.memo[`who:${ctx.subject}`] ??= { ...person(ctx) };
      ctx.ui.caption('One customer speaks up.', 'First, Meko is asked what it can find about them right now.');
      return probe(ctx, 'before');
    },
    async play(ctx, probes) {
      const who = ctx.memo[`who:${ctx.subject}`];
      knock();
      ctx.apply({ ...ctx.model, target: ctx.subject, safelight: true, hot: [], marks: [who.name, who.phone, who.email] }, { animate: true });
      ctx.ui.caption(`${who.name} asks to be forgotten.`, '“Delete what you know about me.” India’s DPDP Act and Europe’s GDPR both give people that right.');
      ctx.lens(ctx.userLens);
      await ctx.view.shot({ kind: 'ids', ids: rowIds(ctx), side: -0.36 }, 2);
      // One long push toward what names them, while the questions fly in.
      ctx.view.shot({ kind: 'ids', ids: rowIds(ctx).slice(0, 2), side: 0.3 }, 6);
      const leading = sum(probes, 'leading');
      ctx.ui.addFact(`Asked for their name, phone and email just now: ${plural(leading, 'answer')} still lead to them`);
      await ctx.view.volley(probes.map((p) => p.term), rowIds(ctx));
    },
  },
  {
    name: 'Find',
    dwell: 2.5,
    async act(ctx) {
      const who = ctx.memo[`who:${ctx.subject}`];
      ctx.ui.caption('The eraser goes looking.', 'It is reading every store Meko has, following the tokens and the threads. Then it deletes, and attacks its own work.');
      ctx.view.busy(true);
      ctx.view.shot({ kind: 'ids', ids: rowIds(ctx), side: -0.4 }, 8);
      // Drafts an earlier erasure had already sealed: this one must not claim them.
      const already = (ctx.memo[`sealed:${ctx.subject}`] ??= ctx.model.items.filter((i) => i.state === 'sealed' || i.shredded).map((i) => i.id));
      try {
        const report = await ctx.once(`erasure:${ctx.subject}`, () => ctx.api('/erasures', { subject_id: ctx.subject }));
        ctx.hall = await ctx.api('/demo/hall');
        return { report, hall: ctx.hall, already };
      } finally {
        ctx.view.busy(false);
      }
    },
    async play(ctx, { report }) {
      const ids = report.found.map((f) => f.id);
      const shown = ids.filter((id) => ctx.model.items.some((i) => i.id === id));
      ctx.ui.caption(`Every trace of ${firstName(ctx.memo[`who:${ctx.subject}`].name)}, one thread at a time.`, 'Including what was made from their notes without ever naming them.');
      // Source first, then what was made from it: the camera never stops on the way.
      const order = lineageOrder(ctx.model.items, shown);
      const byId = new Map(report.found.map((f) => [f.id, f]));
      // They step out of their lines on to one of their own, so the camera passes nothing else.
      ctx.view.stage?.(order); // not awaited: the camera sets off with them
      await ctx.view.trail(
        order,
        (id) => {
          const item = ctx.model.items.find((i) => i.id === id);
          if (!item) return;
          ctx.apply({ ...ctx.model, hot: [...ctx.model.hot, id] }, { animate: true });
          ctx.ui.addFact(`${kindOf(item)} ${shortId(id)}: found by ${byId.get(id).found_by.join(' + ')}`);
        },
        Math.min(11, 1.15 * order.length),
      );
      const readers = [...new Set(report.exposure.map((e) => e.agent))];
      ctx.view.shot({ kind: 'ids', ids: shown, side: -0.45 }, 2);
      ctx.ui.addFact(`${plural(report.found.length, 'trace')} in all${readers.length ? `, already read by the ${readers.join(' and ')} agent${readers.length > 1 ? 's' : ''}` : ''}`);
    },
  },
  {
    name: 'Wash',
    dwell: 2.5,
    async play(ctx) {
      const { report, hall, already } = ctx.data.Find;
      ctx.view.stage?.(null);
      const states = new Map(report.found.map((f) => [f.id, { state: isPending(report, f.id) ? 'review' : stateFor(f.action), by: f.found_by }]));
      const washedIds = [...states.keys()];
      const deleted = report.found.filter((f) => stateFor(f.action) === 'washed');
      const failed = report.found.filter((f) => stateFor(f.action) === 'failed');
      ctx.ui.caption('Washed out.', 'What can be deleted is deleted. What Meko cannot delete loses its key, and is unreadable from then on.');
      const next = withHall(setStates(ctx.model, states), hall);
      await ctx.apply({ ...next, hot: next.hot.filter((id) => states.get(id)?.state !== 'washed') }, { animate: true });
      const gone = deleted.filter((f) => !hall.items.some((i) => i.id === f.id)).length;
      ctx.ui.caption(failed.length || gone !== deleted.length ? 'Washed, but not all of it.' : 'Washed out.', washStory(report, new Set(already)), [`Storage read again: ${gone} of ${deleted.length} deleted records are gone`]);
      await ctx.view.shot({ kind: 'ids', ids: washedIds.filter((id) => ctx.model.items.some((i) => i.id === id)), side: -0.3 }, 2.4);
    },
  },
  {
    name: 'Attack',
    dwell: 1.5,
    async act(ctx) {
      ctx.ui.caption('The attacker tries to get them back…', 'Searching for the erased person, just as before.');
      return probe(ctx, 'after');
    },
    async play(ctx, probes) {
      const { report } = ctx.data.Find;
      const before = sum(ctx.data.Request, 'leading');
      const leading = sum(probes, 'leading');
      const ids = rowIds(ctx);
      ctx.ui.caption('Then it tries to get them back.', attackSentence(report.attack));
      await ctx.view.shot({ kind: 'ids', ids, side: -0.3 }, 2);
      const who = ctx.memo[`who:${ctx.subject}`];
      const flight = ctx.view.volley(probes.map((p) => p.term), ids);
      for (const term of [who.name, who.phone, who.email]) {
        const mine = probes.filter((p) => p.term === term);
        ctx.ui.addFact(`“${term}”: ${sum(mine, 'answers')} answers, ${sum(mine, 'leading')} lead to them`);
        await ctx.clock.wait(0.6);
      }
      await flight;
      ctx.ui.addFact(`Asked again just now: ${leading} answers lead to them. Before the erasure: ${before}`);
    },
  },
  {
    name: 'Review',
    dwell: 1,
    async play(ctx) {
      const found = ctx.data.Find;
      const first = firstName(ctx.memo[`who:${ctx.subject}`].name);
      const decisions = (ctx.memo[`decisions:${ctx.subject}`] ??= { report: found.report, made: {} });
      let { report } = decisions;
      const waiting = () => openItems(report).filter((e) => !decisions.made[e.id]);
      const open = () => (report.status === 'complete' ? '' : ` Still open: ${unfinished(report).join(' ')}`);
      if (!openItems(found.report).length) {
        ctx.ui.caption(report.status === 'complete' ? 'Nothing is left for a person to decide.' : 'Nothing here can be settled by a click.', `The backend reports: ${report.status}.${open()}`);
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
      const story = ctx.story();
      while (waiting().length) {
        const entry = waiting()[0];
        const item = ctx.model.items.find((i) => i.id === entry.id);
        ctx.ui.caption(
          asked++ ? 'And one more.' : 'Some things a machine should not decide.',
          `The backend kept this ${item ? kindOf(item).toLowerCase() : 'record'} back because ${because(entry.why, first)}. Read it, then choose.`,
        );
        if (item) await ctx.view.shot({ kind: 'ids', ids: [entry.id] }, 2);
        const decision = await ctx.ui.ask(
          item?.shown ?? entry.id,
          [
            { label: `Keep it: not about ${first}`, value: 'keep', primary: true },
            { label: 'Delete it', value: 'delete' },
          ],
          item && item.stored !== item.shown ? item.stored : '',
        );
        if (!decision) return; // left undecided: the report stays needs_review, and says so
        // No Replay or Next while the decision is on its way.
        ctx.busy(true);
        const answer = await ctx.attempt(() => ctx.api(`/erasures/${ctx.subject}/review`, { item_id: entry.id, decision }));
        // The viewer may have left while the backend was answering: ask nothing more.
        if (ctx.story() !== story) return;
        if (!answer) return 'stop';
        report = answer;
        decisions.made[entry.id] = decision;
        decisions.report = report;
        const room = await ctx.attempt(() => ctx.api('/demo/hall'));
        if (!room) return 'stop';
        ctx.hall = room;
        ctx.busy(false);
        const next = setStates(ctx.model, new Map([[entry.id, { state: after(entry.id, decision) }]]));
        if (decision === 'delete') {
          // Their choice is the beat: in front of the camera, over the water, then the new seal.
          ctx.ui.caption('Deleting it…', 'The backend has removed the record. Watch it wash out.');
          await ctx.apply(withHall(next, ctx.hall), { animate: true });
          if (ctx.story() !== story) return;
          ctx.ui.caption('Gone.', 'A new report recording your decision has been sealed onto the chain.', [`New seal ${report.hash.slice(0, 16)}…`, `Follows ${report.prev_hash.slice(0, 16)}…`]);
          await ctx.view.shot({ kind: 'ids', ids: [entry.id] }, 1.6);
          await ctx.clock.wait(0.8);
        } else {
          ctx.ui.caption('Kept.', 'Your decision is sealed into a new report on the chain.', [`New seal ${report.hash.slice(0, 16)}…`]);
          await ctx.apply(withHall(next, ctx.hall), { animate: true });
          await ctx.clock.wait(2);
        }
        if (ctx.story() !== story) return;
      }
      ctx.ui.caption('Decided.', `A new report saying so has been added to the chain. The backend now reports: ${report.status}.${open()}`);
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
      // The proof, on its own: the same questions, asked before and after.
      const proof = ctx.data.Request && ctx.data.Attack ? { before: sum(ctx.data.Request, 'leading'), after: sum(ctx.data.Attack, 'leading') } : null;
      if (proof) {
        const first = firstName(ctx.memo[`who:${ctx.subject}`].name);
        ctx.ui.caption('', '');
        // In the 3D room the figures are two prints that develop; the flat room lays them over the page.
        const inRoom = !!ctx.view.proof;
        if (inRoom) {
          ctx.view.proof(first, proof);
          ctx.ui.announce(`${proof.before} answers led to them before the erasure; ${proof.after} after it.`);
        } else ctx.ui.proof(first, proof);
        await ctx.clock.wait(2.4);
        if (inRoom) ctx.view.proofAfter();
        else ctx.ui.proofAfter();
        await ctx.clock.wait(3);
        ctx.view.clearProof?.();
        ctx.ui.clearProof();
      }
      const open = {
        incomplete: ['The report says what failed.', 'Something could not be removed, so it is marked incomplete. The details are under “Still open”.'],
        needs_review: ['The report says what is still open.', 'It is not marked complete while anything is waiting.'],
      };
      ctx.ui.caption(
        ...(complete
          ? ['The report develops.', 'Sealed into a chain: change one letter of an old report and the check fails. Someone who can rewrite the whole database could redo the chain, so publish the latest seal elsewhere.']
          : (open[report.status] ?? open.needs_review)),
      );
      chime();
      await ctx.view.develop(report, proof);
      await ctx.clock.wait(2.5);
      ctx.showReport(report);
      await ctx.view.shot({ kind: 'report' }, 1.4);
    },
  },
];
