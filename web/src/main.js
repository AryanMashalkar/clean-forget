import '@fontsource/im-fell-english/latin-400.css';
import '@fontsource/im-fell-english/latin-400-italic.css';
import '@fontsource/im-fell-dw-pica/latin-400.css';
import '@fontsource/atkinson-hyperlegible/latin-400.css';
import '@fontsource/atkinson-hyperlegible/latin-700.css';
import '@fontsource/atkinson-hyperlegible-mono/latin-400.css';
import './style.css';
import { ApiError, call, clearToken, doing, hasToken, pairFromLink, setToken } from './api.js';
import { Clock } from './clock.js';
import { $, h } from './dom.js';
import { Film } from './film.js';
import { FlatView } from './hall/flat.js';
import { loadFonts } from './hall/textures.js';
import { HallView } from './hall/view3d.js';
import { emptyModel, firstName, kindOf, openItems, roster, shortId, withHall } from './model.js';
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
  userLens: 'stored',

  /** Which view the prints show: what Meko holds, or what a reader with the vault gets. */
  lens(lens) {
    const reader = lens === 'reader';
    $('#lens').textContent = reader ? 'Show stored view' : 'Show reader’s view';
    $('#lens').setAttribute('aria-pressed', reader);
    $('#lens-note').hidden = !reader;
    const done = this.view.setLens(lens);
    describeRoom();
    return done;
  },
  emptyModel: () => ({ ...emptyModel(), hot: [], marks: [] }),

  apply(model, options) {
    this.model = model;
    describeRoom();
    return this.view.setModel(model, options);
  },

  /** A backend call, with what it is waiting for shown once it is slow. */
  async api(path, body) {
    const started = Date.now();
    const timer = setInterval(() => {
      const s = Math.round((Date.now() - started) / 1000);
      if (s >= 3) ui.waiting(`Still waiting for the backend: ${doing(path)}, ${s} s`);
    }, 500);
    try {
      const reply = await call(path, body);
      // Another tab can reset the room under a story; nothing it says about the new one belongs here.
      if (path === '/demo/hall' && document.body.dataset.mode !== 'explore' && otherRoom(reply)) throw new ApiError(409, 'The room was reset.');
      return reply;
    } finally {
      clearInterval(timer);
      ui.waiting('');
    }
  },

  async once(key, run) {
    if (!(key in this.memo)) this.memo[key] = await run();
    return this.memo[key];
  },

  /** Run something that talks to the backend; on failure say so and offer to try again.
   * Null means given up: by the viewer, or because they have moved on. */
  async attempt(run) {
    const story = film.run;
    for (;;) {
      try {
        return (await run()) ?? true;
      } catch (error) {
        if (!(error instanceof ApiError)) console.error(error);
        if (film.run !== story) return null;
        if (error.status === 401) {
          await signIn('The server did not accept that token.');
          continue;
        }
        const reset = document.body.dataset.mode !== 'explore' && (await roomWasReset());
        if (film.run !== story) return null;
        const choice = await ui.error(reset ? 'The room was reset somewhere else, perhaps in another tab, so this story cannot go on.' : error.message, [
          reset ? { label: 'Start over', value: 'over' } : { label: 'Try again', value: 'retry' },
          { label: 'Stop here and look around', value: 'stop' },
        ]);
        if (film.run !== story || choice === null) return null;
        if (choice === 'over') {
          preparing = null;
          runStory();
          return null;
        }
        if (choice === 'stop') return null;
      }
    }
  },

  /** Changes whenever the running story is left or restarted. */
  story: () => film.run,

  /** A write is in flight: nothing may restart or skip the scene under it. */
  busy(on) {
    film.acting = on;
    ctx.onScene(film.index);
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
    ui.announce(`The erasure report is shown. Status: ${report.status}.`);
    ui.panel(
      ...ui.report(report, [
        { label: 'Check the chain', primary: true, run: checkChain },
        { label: 'Explore the room', run: () => explore() },
      ]),
    );
  },
};

const film = new Film(ctx);

const ids = (hall) => hall.people.map((p) => p.subject_id).join();
const otherRoom = (hall) => !!ctx.hall && ids(hall) !== ids(ctx.hall);
const roomWasReset = () => call('/demo/hall').then(otherRoom, () => false);

/** In the 3D film the prints are pixels on a canvas, so their words are also kept here for screen readers. */
function describeRoom() {
  const shown = !flat && document.body.dataset.mode === 'film' ? ctx.model.items : [];
  $('#room-text').replaceChildren(...shown.map((i) => h('li', {}, `${kindOf(i)}: ${i.state === 'washed' ? 'deleted' : i.state === 'sealed' ? 'ciphertext only' : (ctx.view.lens === 'reader' && i.shown) || i.stored}`)));
}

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
  const lens = ctx.view?.lens ?? 'stored';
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
  const view = ctx.view;
  view.canvas?.addEventListener('webglcontextlost', (event) => {
    // destroy() loses the context on purpose; only a view still in use falls back to flat.
    if (ctx.view !== view) return;
    event.preventDefault();
    flat = true;
    makeView();
  });
  ctx.view.insets = () => ui.insets();
  ctx.view.lens = lens;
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
  describeRoom();
}

/** The room the story starts from: four registered people and nothing written about them yet. */
const fresh = (hall) => hall.ready && hall.items.every((i) => i.role === 'brand') && hall.people.every((p) => p.status === 'active');

async function runStory() {
  await film.halt();
  ui.closePanel();
  mode('film');
  ctx.lens(ctx.userLens);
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
  stir();
}

async function explore() {
  await film.halt();
  ui.closePanel();
  mode('explore');
  clock.paused = false;
  const hall = await ctx.attempt(() => ctx.api('/demo/hall'));
  if (hall) {
    if (otherRoom(hall)) ctx.model = ctx.emptyModel();
    ctx.hall = hall;
    ctx.apply({ ...withHall(ctx.model, hall), target: null, safelight: false, hot: [], marks: [] });
  }
  ui.caption('Look around.', ctx.view.controls ? 'Drag to turn, scroll to come closer, click a print to read it. Arrow keys move, + and − zoom, 0 brings you back.' : 'Choose a print to read it.');
  ui.waiting('');
  $('#next').disabled = $('#pause').disabled = $('#replay').disabled = true;
  $('#skip').textContent = 'Explore';
  browse();
  const at = document.activeElement;
  if (!at || at === document.body || at.disabled || !at.getClientRects().length) $('#browse-box summary').focus({ preventScroll: true });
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
    let armedAt = 0;
    return h(
      'details',
      { open: false },
      h('summary', {}, p.name ?? `Erased person ${shortId(p.subject_id.slice(2))}`),
      list(ids),
      p.status !== 'erased' &&
        h('button', {
          type: 'button',
          class: 'erase',
          // A held Enter repeats the click: that is one press, not a confirmation.
          onkeydown: (event) => event.repeat && event.preventDefault(),
          onclick: (event) => {
            const button = event.currentTarget;
            if (!arm) {
              button.textContent = `Press again to erase ${firstName(p.name)} for good`;
              button.classList.add('armed');
              armedAt = performance.now();
              arm = setTimeout(() => {
                arm = null;
                button.textContent = `Erase ${firstName(p.name)}`;
                button.classList.remove('armed');
              }, 5000);
              return;
            }
            // The second half of a double-click is not a second decision either.
            if (event.detail > 1 || performance.now() - armedAt < 700) return;
            clearTimeout(arm);
            eraseFromExplore(p.subject_id);
          },
        }, `Erase ${firstName(p.name)}`),
      report && h('button', { type: 'button', onclick: () => openReport(p.subject_id) }, open ? `Report: ${open} to decide` : `Report: ${report.status}`),
    );
  });
  const team = model.items.filter((i) => i.about.length !== 1).map((i) => i.id);
  $('#browse-list').replaceChildren(
    reports.length > 0 ? tryBox() : '',
    ...groups,
    h('details', {}, h('summary', {}, 'The team’s shared work'), list(team)),
    h('div', { class: 'choices' }, h('button', { type: 'button', class: 'primary', onclick: runStory }, 'Run the story again'), reports.length > 0 && h('button', { type: 'button', onclick: chainOnly }, 'Check the chain')),
    h('p', { id: 'browse-chain', 'aria-live': 'polite' }),
  );
}

/** After an erasure: the viewer's own attempt. The words go to the backend once and are kept nowhere. */
function tryBox() {
  const input = h('input', { type: 'text', id: 'try', maxlength: '200', minlength: '2', required: true, autocomplete: 'off', spellcheck: 'false' });
  const button = h('button', { type: 'submit' }, 'Search');
  return h(
    'form',
    {
      class: 'try',
      onsubmit: async (event) => {
        event.preventDefault();
        button.disabled = true;
        const result = await ctx.attempt(() => ctx.api('/demo/try', { text: input.value }));
        button.disabled = false;
        if (!result || result === true) return;
        if (innerWidth <= 860) $('#browse-box').open = false;
        ui.panel(h('button', { type: 'button', class: 'close', onclick: () => ui.closePanel() }, 'Back'), ...ui.tried(result));
        $('#panel .close')?.focus({ preventScroll: true });
      },
    },
    h('label', { for: 'try' }, 'Try to get them back'),
    h('p', {}, 'Type a name, a number, anything you remember about them.'),
    input,
    button,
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
      for (const button of document.querySelectorAll('#panel .decide button')) button.disabled = true;
      const done = await ctx.attempt(() => ctx.api(`/erasures/${subject}/review`, { item_id: entry.id, decision }));
      if (!done) {
        for (const button of document.querySelectorAll('#panel .decide button')) button.disabled = false;
        return;
      }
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
  const why = h('div', { class: 'why', 'aria-live': 'polite' }, h('p', {}, 'Asking why…'));
  ui.panel(
    ...ui.reading(item, ctx.model, Object.values(ctx.hall.reports), {
      onPick: pick,
      onClose: () => {
        ui.closePanel();
        ctx.view.shot({ kind: 'overview' }, 1.4).then(() => ctx.view.explore(true));
      },
    }),
    why,
  );
  loadWhy(id, why);
  ctx.view.shot({ kind: 'ids', ids: [id] }, 1.4).then(() => ctx.view.explore(true));
  $('#panel .close')?.focus({ preventScroll: true });
}

// -- controls -----------------------------------------------------------------------------------

/** Its own quiet failure: the print stays readable if this does not load. */
async function loadWhy(id, node) {
  try {
    ui.why(node, await ctx.api(`/items/${encodeURIComponent(id)}/why`));
  } catch (error) {
    node.replaceChildren(h('p', {}, error.message), h('button', { type: 'button', onclick: () => loadWhy(id, node) }, 'Try again'));
  }
}

function togglePause() {
  if (!film.playing) return;
  clock.paused = !clock.paused;
  stir();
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
$('#lens').addEventListener('click', () => {
  ctx.userLens = ctx.view.lens === 'reader' ? 'stored' : 'reader';
  ctx.lens(ctx.userLens);
});
$('#flat').addEventListener('click', () => {
  flat = !flat;
  makeView();
});
motion.addEventListener('change', makeView);
let stirred = 0;
function stir() {
  document.body.classList.remove('idle');
  clearTimeout(stirred);
  stirred = setTimeout(() => film.playing && !clock.paused && document.body.dataset.mode === 'film' && document.body.classList.add('idle'), 2500);
}
for (const name of ['pointermove', 'pointerdown', 'keydown']) addEventListener(name, stir);
addEventListener('resize', () => ui.onResize());
addEventListener('keydown', (event) => {
  if (!$('#error').hidden) {
    // Nothing behind the failure box takes keys; Tab stays inside it.
    if (event.key === 'Escape') ui.settleError('stop');
    else if (event.key === 'Tab') {
      const buttons = [...document.querySelectorAll('#error button')];
      const next = (buttons.indexOf(document.activeElement) + (event.shiftKey ? buttons.length - 1 : 1)) % buttons.length;
      buttons[next].focus();
      event.preventDefault();
    }
    return;
  }
  if (!$('#pair').hidden || event.target.closest('input, textarea') || event.ctrlKey || event.metaKey || event.altKey) return;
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
  } else if (document.body.dataset.mode === 'explore' && !event.target.closest('#panel, #browse-list')) {
    const moves = { ArrowLeft: [-0.6, 0], ArrowRight: [0.6, 0], ArrowUp: [0, 0.6], ArrowDown: [0, -0.6] };
    if (moves[event.key]) ctx.view.nudge(...moves[event.key]);
    else if (event.key === '+' || event.key === '=') ctx.view.nudge(0, 0, 0.88);
    else if (event.key === '-') ctx.view.nudge(0, 0, 1.14);
    else if (event.key === '0') ctx.view.shot({ kind: 'overview' }, 0.8).then(() => ctx.view.explore(true));
    else return;
    event.preventDefault();
  }
});

async function signIn(message) {
  clearToken();
  while (!setToken(await ui.askToken(message))) message = 'That is not a token: it has spaces or characters a token never has. Paste it again.';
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
  let why = 'This room shows live data from your local server, so it needs the API token.';
  try {
    await pairFromLink();
  } catch (error) {
    // Used or wrong link: say which, in the server's words.
    why = error.detail ? `The server says ${error.detail}.` : error.message;
  }
  if (!hasToken()) await signIn(why);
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
  // Framed at once, so that the first picture is the room and not one giant name tag.
  ctx.view.shot({ kind: 'title' }, 0);
  $('#run').disabled = $('#look').disabled = false;
  $('#title-note').textContent = `In the room now: ${roster(hall.people)}. All synthetic.${hall.llm === 'offline' ? ' No language model is connected: the agents follow fixed rules.' : ''}`;
  ui.onResize();
  ctx.view.shot({ kind: 'title' }, 3);
  if (fresh(hall) && (await prepare())) {
    if (document.body.dataset.mode === 'title') ctx.view.shot({ kind: 'title' }, 3);
    if (document.body.dataset.mode === 'explore') browse();
  }
}

boot();
