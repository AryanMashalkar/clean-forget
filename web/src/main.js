import '@fontsource/im-fell-english/latin-400.css';
import '@fontsource/im-fell-english/latin-400-italic.css';
import '@fontsource/im-fell-dw-pica/latin-400.css';
import '@fontsource/atkinson-hyperlegible/latin-400.css';
import '@fontsource/atkinson-hyperlegible/latin-700.css';
import '@fontsource/atkinson-hyperlegible-mono/latin-400.css';
import './style.css';
import { ApiError, call, clearToken, hasToken, pairFromLink, setToken } from './api.js';
import { Clock } from './clock.js';
import { $, h } from './dom.js';
import { Film } from './film.js';
import { FlatView } from './hall/flat.js';
import { loadFonts } from './hall/textures.js';
import { HallView } from './hall/view3d.js';
import { emptyModel, firstName, kindOf, openItems, shortId, withHall } from './model.js';
import * as sound from './sound.js';
import { scenes } from './story.js';
import { UI } from './ui.js';

const clock = new Clock();
const motion = matchMedia('(prefers-reduced-motion: reduce)');
let flat = false;
let resizing = 0;

const ui = new UI(() => {
  // Overlays changed size: reframe the current shot around them.
  cancelAnimationFrame(resizing);
  resizing = requestAnimationFrame(() => ctx.view?.reframe?.());
});

const ctx = {
  clock,
  ui,
  view: null,
  model: { ...emptyModel(), hot: [], marks: [] },
  hall: null,
  memo: {},
  data: {},
  snapshots: [],
  subject: null,
  emptyModel: () => ({ ...emptyModel(), hot: [], marks: [] }),

  apply(model, options) {
    this.model = model;
    return this.view.setModel(model, options);
  },

  /** A backend call, with what it is waiting for shown once it is slow. */
  async api(path, body) {
    const started = Date.now();
    const timer = setInterval(() => {
      const s = Math.round((Date.now() - started) / 1000);
      if (s >= 3) ui.waiting(`Still waiting for the backend: ${path}, ${s} s`);
    }, 500);
    try {
      return await call(path, body);
    } finally {
      clearInterval(timer);
      ui.waiting('');
    }
  },

  async once(key, run) {
    if (!(key in this.memo)) this.memo[key] = await run();
    return this.memo[key];
  },

  /** Run something that talks to the backend; on failure say so and offer to try again. */
  async attempt(run) {
    for (;;) {
      try {
        return (await run()) ?? true;
      } catch (error) {
        if (!(error instanceof ApiError)) console.error(error);
        if (error.status === 401) {
          await signIn('The server did not accept that token.');
          continue;
        }
        const choice = await ui.error(error.message, [
          { label: 'Try again', value: 'retry' },
          { label: 'Stop here and look around', value: 'stop' },
        ]);
        if (choice === 'stop') return null;
      }
    }
  },

  onScene(i) {
    $('#scenes').replaceChildren(
      ...scenes.map((s, n) => h('li', { class: n < i ? 'done' : n === i ? 'now' : '', 'aria-current': n === i ? 'step' : null }, h('span', {}, s.name))),
    );
    $('#next').disabled = film.acting || !film.playing;
    $('#replay').disabled = film.acting;
    $('#pause').disabled = !film.playing;
    $('#pause').textContent = clock.paused ? 'Resume' : 'Pause';
    $('#skip').textContent = film.playing ? 'Skip to explore' : 'Explore';
    document.body.dataset.scene = scenes[i].name;
  },

  stopped() {
    explore();
  },

  showReport(report) {
    ui.panel(
      ...ui.report(report, [
        { label: 'Check the chain', primary: true, run: checkChain },
        { label: 'Explore the room', run: () => explore() },
      ]),
    );
  },
};

const film = new Film(ctx);

// The agents' work for a fresh room, done while the title is up: the prints drop in as the backend
// answers, and the film then plays from those same answers.
let preparing = null;

function prepare() {
  Object.assign(ctx, { memo: {}, data: {}, snapshots: [], subject: ctx.hall.people[0].subject_id });
  preparing = (async () => {
    for (const scene of scenes.filter((s) => s.name === 'Notes' || s.name === 'Campaign')) {
      const data = await ctx.attempt(() => scene.act(ctx));
      if (data === null) return false;
      ctx.data[scene.name] = data;
    }
    return true;
  })();
  return preparing;
}

async function checkChain() {
  const result = await ctx.attempt(() => ctx.api('/reports/verify'));
  if (result) ui.chain(result);
}

// -- views --------------------------------------------------------------------------------------

function makeView() {
  ctx.view?.destroy();
  const host = $('#stage');
  const options = { reduced: motion.matches, onPick: (id) => pick(id) };
  if (!flat) {
    try {
      ctx.view = new HallView(host, clock, options);
    } catch (error) {
      console.warn('No WebGL here, showing the flat room.', error);
      flat = true;
      $('#flat').hidden = true;
    }
  }
  if (flat) ctx.view = new FlatView(host, clock, options);
  document.body.classList.toggle('is-flat', flat);
  $('#flat').textContent = flat ? '3D room' : 'Flat view';
  ctx.view.canvas?.addEventListener('webglcontextlost', (event) => {
    event.preventDefault();
    flat = true;
    makeView();
  });
  ctx.view.insets = () => ui.insets();
  ctx.view.setModel(ctx.model);
  ctx.view.shot({ kind: document.body.dataset.mode === 'title' ? 'title' : 'overview' }, 0);
  if (document.body.dataset.mode === 'explore') ctx.view.explore(true);
}

// -- modes --------------------------------------------------------------------------------------

function mode(name) {
  document.body.dataset.mode = name;
  $('#stage').inert = name === 'title'; // the title is in front of the room
  $('#title').hidden = name !== 'title';
  $('#lower').hidden = name === 'title';
  $('#browse').hidden = name !== 'explore';
  if (name !== 'explore') ctx.view.explore(false);
}

/** The room the story starts from: four registered people and nothing written about them yet. */
const fresh = (hall) => hall.ready && hall.items.every((i) => i.role === 'brand') && hall.people.every((p) => p.status === 'active');

async function runStory() {
  await film.halt();
  ui.closePanel();
  mode('film');
  ui.caption('Opening a fresh room…', 'Four new synthetic customers are being registered.');
  // A room prepared on this page is ready unless someone has been erased from it since.
  if (!preparing || !(await preparing) || !ctx.hall.people.every((p) => p.status === 'active')) {
    const hall = await ctx.attempt(() => ctx.api('/demo/reset', {}));
    if (!hall) return explore();
    ctx.hall = hall;
    preparing = null;
    Object.assign(ctx, { memo: {}, data: {}, snapshots: [] });
  }
  ctx.apply(ctx.emptyModel());
  film.start(0, ctx.hall.people[0].subject_id, true);
  $('#pause').focus({ preventScroll: true });
}

async function explore() {
  await film.halt();
  ui.closePanel();
  mode('explore');
  clock.paused = false;
  const hall = await ctx.attempt(() => ctx.api('/demo/hall'));
  if (hall) {
    ctx.hall = hall;
    ctx.apply({ ...withHall(ctx.model, hall), target: null, safelight: false, hot: [], marks: [] });
  }
  ui.caption('Look around.', ctx.view.controls ? 'Drag to turn, scroll to come closer, click a print to read it. Arrow keys move; + and − zoom.' : 'Choose a print to read it.');
  ui.waiting('');
  $('#next').disabled = $('#pause').disabled = $('#replay').disabled = true;
  $('#skip').textContent = 'Explore';
  browse();
  await ctx.view.shot({ kind: 'overview' }, 1.6);
  if (document.body.dataset.mode === 'explore') ctx.view.explore(true);
}

/** The keyboard way into the room: people, their prints, and what can be done. */
function browse() {
  const { model, hall } = ctx;
  const reports = Object.entries(hall?.reports ?? {});
  const list = (ids) =>
    h(
      'ul',
      {},
      ids.map((id) => {
        const item = model.items.find((i) => i.id === id);
        return h('li', {}, h('button', { type: 'button', class: 'link', onclick: () => pick(id) }, `${kindOf(item)} ${shortId(id)}${item.state === 'washed' ? ' (deleted)' : item.state === 'sealed' ? ' (ciphertext)' : ''}`));
      }),
    );
  const groups = model.people.map((p) => {
    const ids = model.items.filter((i) => i.about.length === 1 && i.about[0] === p.subject_id).map((i) => i.id);
    const report = hall.reports[p.subject_id];
    const open = report ? openItems(report).length : 0;
    let arm = null;
    return h(
      'details',
      { open: false },
      h('summary', {}, p.name ?? `Erased person ${shortId(p.subject_id.slice(2))}`),
      list(ids),
      p.status !== 'erased' &&
        h('button', {
          type: 'button',
          class: 'erase',
          onclick: (event) => {
            const button = event.currentTarget;
            if (!arm) {
              button.textContent = `Press again to erase ${firstName(p.name)} for good`;
              button.classList.add('armed');
              arm = setTimeout(() => {
                arm = null;
                button.textContent = `Erase ${firstName(p.name)}`;
                button.classList.remove('armed');
              }, 5000);
              return;
            }
            clearTimeout(arm);
            eraseFromExplore(p.subject_id);
          },
        }, `Erase ${firstName(p.name)}`),
      report && h('button', { type: 'button', onclick: () => openReport(p.subject_id) }, open ? `Report: ${open} to decide` : `Report: ${report.status}`),
    );
  });
  const team = model.items.filter((i) => i.about.length !== 1).map((i) => i.id);
  $('#browse-list').replaceChildren(
    ...groups,
    h('details', {}, h('summary', {}, 'The team’s shared work'), list(team)),
    h('div', { class: 'choices' }, h('button', { type: 'button', class: 'primary', onclick: runStory }, 'Run the story again'), reports.length > 0 && h('button', { type: 'button', onclick: chainOnly }, 'Check the chain')),
    h('p', { id: 'browse-chain', 'aria-live': 'polite' }),
  );
}

async function chainOnly() {
  const r = await ctx.attempt(() => ctx.api('/reports/verify'));
  if (r) $('#browse-chain').textContent = r.valid ? `Chain intact: ${r.reports} reports.` : `Chain broken at report ${r.broken_at}.`;
}

function openReport(subject) {
  const report = ctx.hall.reports[subject];
  const decide = openItems(report).map((entry) => {
    const item = ctx.model.items.find((i) => i.id === entry.id);
    const send = async (decision) => {
      const done = await ctx.attempt(() => ctx.api(`/erasures/${subject}/review`, { item_id: entry.id, decision }));
      if (!done) return;
      await explore();
      openReport(subject);
    };
    return h(
      'div',
      { class: 'decide' },
      h('p', { class: 'quote' }, item?.shown ?? entry.id),
      h('p', {}, `Why it is waiting: ${entry.why ?? entry.what}.`),
      h('div', { class: 'choices' }, h('button', { type: 'button', onclick: () => send('keep') }, 'Keep it'), h('button', { type: 'button', onclick: () => send('delete') }, 'Delete it')),
    );
  });
  ui.panel(
    h('button', { type: 'button', class: 'close', onclick: () => ui.closePanel() }, 'Back'),
    ...decide,
    ...ui.report(report, [{ label: 'Check the chain', primary: true, run: checkChain }]),
  );
}

async function eraseFromExplore(subject) {
  if (preparing) await preparing;
  ui.closePanel();
  mode('film');
  Object.assign(ctx, { memo: {}, data: {}, snapshots: [] });
  preparing = null;
  ctx.model = { ...ctx.model, hot: [], marks: [] };
  film.start(scenes.findIndex((s) => s.name === 'Request'), subject, true);
}

function pick(id) {
  if (document.body.dataset.mode !== 'explore') return;
  const item = ctx.model.items.find((i) => i.id === id);
  if (!item) return;
  if (innerWidth <= 860) $('#browse-box').open = false;
  ui.panel(
    ...ui.reading(item, ctx.model, Object.values(ctx.hall.reports), {
      onPick: pick,
      onClose: () => {
        ui.closePanel();
        ctx.view.shot({ kind: 'overview' }, 1.4).then(() => ctx.view.explore(true));
      },
    }),
  );
  ctx.view.shot({ kind: 'ids', ids: [id] }, 1.4).then(() => ctx.view.explore(true));
  $('#panel .close')?.focus({ preventScroll: true });
}

// -- controls -----------------------------------------------------------------------------------

function togglePause() {
  if (!film.playing) return;
  clock.paused = !clock.paused;
  $('#pause').textContent = clock.paused ? 'Resume' : 'Pause';
}

$('#browse-box').addEventListener('toggle', () => {
  if (!ctx.view.controls?.enabled) return;
  ctx.view.shot(ctx.view.spec, 0.9).then(() => ctx.view.explore(true));
});
$('#run').addEventListener('click', runStory);
$('#look').addEventListener('click', explore);
$('#pause').addEventListener('click', togglePause);
$('#next').addEventListener('click', () => {
  clock.paused = false;
  $('#pause').textContent = 'Pause';
  film.next();
});
$('#replay').addEventListener('click', () => film.replay());
$('#skip').addEventListener('click', explore);
$('#sound').addEventListener('click', (e) => {
  const on = sound.toggle();
  e.currentTarget.textContent = on ? 'Sound on' : 'Sound off';
  e.currentTarget.setAttribute('aria-pressed', on);
});
$('#flat').addEventListener('click', () => {
  flat = !flat;
  makeView();
});
motion.addEventListener('change', makeView);
addEventListener('resize', () => ui.onResize());
addEventListener('keydown', (event) => {
  if (event.target.closest('input, textarea') || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === 'Escape') {
    if (document.body.dataset.mode === 'explore') $('#panel .close')?.click();
    return;
  }
  if (document.body.dataset.mode === 'film') {
    if (event.key === 'ArrowRight') film.next();
    if (event.key === 'r') film.replay();
    if (event.key === 'k' || (event.key === ' ' && !event.target.closest('button, summary'))) {
      event.preventDefault();
      togglePause();
    }
  } else if (document.body.dataset.mode === 'explore' && !event.target.closest('#panel, #browse')) {
    const moves = { ArrowLeft: [-0.6, 0], ArrowRight: [0.6, 0], ArrowUp: [0, 0.6], ArrowDown: [0, -0.6] };
    if (moves[event.key]) ctx.view.nudge(...moves[event.key]);
    else if (event.key === '+' || event.key === '=') ctx.view.nudge(0, 0, 0.88);
    else if (event.key === '-') ctx.view.nudge(0, 0, 1.14);
    else return;
    event.preventDefault();
  }
});

async function signIn(message) {
  clearToken();
  setToken(await ui.askToken(message));
}

async function boot() {
  document.body.dataset.mode = 'title';
  $('#stage').inert = true;
  await loadFonts();
  makeView();
  ui.onResize();
  let last = performance.now();
  const frame = (now) => {
    const dt = Math.min((now - last) / 1000, 0.25);
    last = now;
    clock.update(dt);
    ctx.view.render(dt);
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
  try {
    await pairFromLink();
  } catch {
    // Used or wrong link: the form below says what to do.
  }
  if (!hasToken()) await signIn('This room shows live data from your local server, so it needs the API token.');
  const hall = await ctx.attempt(async () => {
    const found = await ctx.api('/demo/hall');
    return found.ready ? found : ctx.api('/demo/reset', {});
  });
  if (!hall) {
    $('#title-note').textContent = 'The backend is not answering. Reload the page to try again.';
    return;
  }
  ctx.hall = hall;
  ctx.apply(withHall(ctx.emptyModel(), hall), { animate: true });
  $('#run').disabled = $('#look').disabled = false;
  $('#title-note').textContent = `In the room now: ${hall.people.map((p) => p.name ?? 'one erased person').join(', ')}. All synthetic.`;
  ui.onResize();
  ctx.view.shot({ kind: 'title' }, 4);
  if (fresh(hall) && (await prepare())) {
    if (document.body.dataset.mode === 'title') ctx.view.shot({ kind: 'title' }, 3);
    if (document.body.dataset.mode === 'explore') browse();
  }
}

boot();
