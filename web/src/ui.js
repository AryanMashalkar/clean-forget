// Captions, controls, the reading and report panels. Text only; no backend calls here.
import { $, h } from './dom.js';
import { kindOf, openItems, plural, shortId, unfinished } from './model.js';

export class UI {
  constructor(onResize) {
    this.onResize = onResize;
    this.asking = null;
    this.failures = [];
    this.opener = null;
  }

  /** Room the overlays take, so that the camera frames what is left. */
  insets() {
    const wide = innerWidth > 860;
    const box = (s) => {
      const node = $(s);
      return node && !node.hidden && node.getClientRects().length ? node.getBoundingClientRect() : null;
    };
    const insets = { top: 66, right: 0, bottom: 0, left: 0 };
    const stage = box('#lower');
    const panel = box('#panel');
    // On a phone with a panel open during the film, the captions move to the top.
    const above = stage && panel && !wide && stage.top < innerHeight / 3;
    if (above) insets.top = stage.bottom;
    else if (stage && stage.height > 4) insets.bottom = innerHeight - stage.top;
    if (panel) {
      if (wide) insets.right = innerWidth - panel.left;
      else insets.bottom = above ? innerHeight - panel.top : Math.max(insets.bottom, innerHeight - panel.top);
    }
    const browse = box('#browse-box[open]');
    if (browse && wide) insets.left = browse.right;
    const title = box('#title .title-copy');
    if (title) {
      if (wide) insets.left = title.right + 12;
      else insets.bottom = innerHeight - title.top;
      insets.top = wide ? 20 : 56;
    }
    return insets;
  }

  caption(title, body = '', facts = []) {
    const node = h(
      'div',
      { class: 'caption-in' },
      h('h2', {}, title),
      body && h('p', {}, body),
      facts.length > 0 && h('ul', { class: 'facts' }, facts.map((f) => h('li', {}, f))),
    );
    $('#caption').replaceChildren(node);
    this.onResize();
  }

  addFact(text) {
    let list = $('#caption .facts');
    if (!list) $('#caption .caption-in')?.append((list = h('ul', { class: 'facts' })));
    list?.append(h('li', {}, text));
    while (list && list.children.length > 4) list.firstChild.remove();
    this.onResize();
  }

  /** Buttons the viewer has to press. Resolves null if the chapter is left without an answer. */
  ask(quote, choices, stored = '') {
    this.cancelAsk();
    return new Promise((resolve) => {
      const action = $('#action');
      const done = (value) => {
        this.asking = null;
        const held = action.contains(document.activeElement);
        action.replaceChildren();
        if (held) $('#pause').focus({ preventScroll: true });
        this.onResize();
        resolve(value);
      };
      this.asking = done;
      action.replaceChildren(
        h('blockquote', { id: 'ask-quote', tabindex: '0' }, quote, stored && h('small', {}, `Meko holds: ${stored.length > 160 ? `${stored.slice(0, 160)}…` : stored}`)),
        h('div', { class: 'choices' }, choices.map((c) => h('button', { type: 'button', class: c.primary ? 'primary' : '', onclick: () => done(c.value) }, c.label))),
      );
      this.onResize();
      // Focus the question, never a choice: Space or Enter meant for "pause" must not decide anything.
      action.focus({ preventScroll: true });
      this.announce(`To decide: ${quote}`);
    });
  }

  cancelAsk() {
    this.asking?.(null);
  }

  /** The before and after, large: both figures are counts from the backend's probe replies. */
  proof(first, { before, after }) {
    const line = (lead, n, rest, cls) => h('p', { class: cls }, h('span', {}, lead), h('strong', {}, String(n)), h('span', {}, rest));
    const said = (n) => (n === 1 ? 'answer led to them' : 'answers led to them');
    $('#proof').replaceChildren(
      line(`Before: Meko was asked for ${first}’s name, phone and email.`, before, said(before), 'before'),
      line('After the wash: the same questions again.', after, after === 1 ? 'answer still leads to them' : 'answers lead to them now', 'after'),
    );
    $('#proof').hidden = false;
    this.announce(`${before} ${said(before)} before the erasure; ${after} after it.`);
  }

  proofAfter() {
    $('#proof .after')?.classList.add('on');
  }

  clearProof() {
    $('#proof').hidden = true;
    $('#proof').replaceChildren();
  }

  waiting(text) {
    $('#waiting').textContent = text;
    $('#waiting').hidden = !text;
  }

  announce(text) {
    $('#announce').textContent = text;
  }

  /** One box for all failures: whoever is waiting gets the same answer, so nobody is left hanging. */
  error(message, choices) {
    return new Promise((resolve) => {
      const box = $('#error');
      this.failures.push(resolve);
      box.replaceChildren(
        h('h2', {}, 'That did not work'),
        h('p', { id: 'error-text' }, message),
        h('div', { class: 'choices' }, choices.map((c, i) => h('button', { type: 'button', class: i ? '' : 'primary', onclick: () => this.settleError(c.value) }, c.label))),
      );
      box.hidden = false;
      box.querySelector('button').focus();
    });
  }

  /** Close the failure box. With no value, whatever was waiting is given up, not retried. */
  settleError(value = null) {
    $('#error').hidden = true;
    for (const resolve of this.failures.splice(0)) resolve(value);
  }

  askToken(message) {
    return new Promise((resolve) => {
      const form = $('#pair');
      const input = h('input', { type: 'password', id: 'token', autocomplete: 'off', required: true, spellcheck: 'false' });
      form.replaceChildren(
        h('h2', {}, 'Open the room'),
        h('p', {}, message),
        h('label', { for: 'token' }, 'API token'),
        input,
        h('p', { class: 'hint' }, 'The terminal running make web printed the command that shows it. By default, in the project folder: ', h('code', {}, "od -An -tx1 .secrets/api.token | tr -d ' \\n'")),
        h('button', { type: 'submit', class: 'primary' }, 'Enter'),
      );
      form.onsubmit = (event) => {
        event.preventDefault();
        form.hidden = true;
        resolve(input.value);
      };
      form.hidden = false;
      input.focus();
    });
  }

  panel(...children) {
    const panel = $('#panel');
    if (panel.hidden) this.opener = document.activeElement;
    panel.replaceChildren(...children.flat().filter(Boolean));
    panel.hidden = children.length === 0;
    panel.scrollTop = 0;
    this.onResize();
  }

  closePanel() {
    const held = $('#panel').contains(document.activeElement);
    $('#panel').hidden = true;
    $('#panel').replaceChildren();
    if (held) {
      const back = this.opener?.isConnected && this.opener.getClientRects().length ? this.opener : $('#browse-box summary');
      back.focus({ preventScroll: true });
    }
    this.onResize();
  }

  report(report, actions) {
    const count = (action) => report.found.filter((f) => f.action === action).length;
    const words = { complete: 'Forgotten', needs_review: 'Not finished: a person still has to decide', incomplete: 'Incomplete: something could not be removed' };
    const row = (label, value) => [h('dt', {}, label), h('dd', {}, value)];
    const agents = [...new Set(report.exposure.map((e) => e.agent))];
    const open = openItems(report).length;
    const left = report.status === 'complete' ? [] : unfinished(report);
    const lessons = (action) => report.lessons.filter((l) => l.action === action).length;
    return [
      h(
        'article',
        { class: `sheet ${report.status}` },
        h('h2', {}, words[report.status] ?? report.status),
        h('p', {}, `For one synthetic customer, named here only as ${report.subject}: the report holds no personal data. Status from the backend: ${report.status}.`),
        h(
          'dl',
          {},
          row('Traces found', String(report.found.length)),
          row('Deleted', String(count('deleted') + count('rewritten'))),
          row('Ciphertext, key destroyed', String(count('shredded (encrypted)'))),
          row('Lessons kept', String(count('kept (lesson)'))),
          lessons('deleted') > 0 && row('Lessons deleted', String(lessons('deleted'))),
          lessons('rewritten') > 0 && row('Lessons rewritten', String(lessons('rewritten'))),
          row('Attacker checks', String(report.attack.probes)),
          row('Recovered', String(report.attack.recovered.length)),
          row('Waiting for a person', String(open)),
          row('Had read it', agents.length ? agents.join(', ') : 'no agent'),
          row('Took', `${report.duration_seconds} s`),
          report.learned?.widen.length > 0 && row('Looked wider in', `${report.learned.widen.join(', ')} (learnt from earlier erasures; ${plural(report.learned.extra_for_review, 'extra record')} flagged)`),
        ),
        left.length > 0 && [h('h3', {}, 'Still open'), h('ul', { class: 'open' }, left.map((l) => h('li', {}, l)))],
        report.reviews?.length > 0 && h('p', {}, `Decided by a person: ${report.reviews.map((r) => `${r.decision} ${shortId(r.id)}`).join(', ')}.`),
        h('h3', {}, 'Seal'),
        h('p', { class: 'hash' }, report.hash),
        h('p', { class: 'hash prev' }, `follows ${report.prev_hash}`),
        h('p', { class: 'verdict', id: 'chain', 'aria-live': 'polite' }),
        h('div', { class: 'choices' }, actions.map((a) => h('button', { type: 'button', class: a.primary ? 'primary' : '', onclick: a.run }, a.label))),
        h('details', {}, h('summary', {}, 'What this report does not cover'), h('ul', {}, report.limitations.map((l) => h('li', {}, l)))),
      ),
    ];
  }

  chain(result) {
    const node = $('#chain');
    if (!node) return;
    node.textContent = result.valid
      ? `Chain checked: ${plural(result.reports, 'report')} in order, nothing altered.`
      : `Chain broken at report ${result.broken_at}. Do not trust these reports.`;
    node.classList.toggle('broken', !result.valid);
  }

  /** The backend's account of one item, added under its reading panel. Text only. */
  why(node, data) {
    const names = (list) => list.map((i) => `${i.store} ${shortId(i.id)}${i.deleted ? ' (deleted)' : ''}`).join(', ') || 'nothing';
    const readers = [...new Set(data.read_by.map((r) => `${r.agent} (${r.via})`))];
    const said = data.erasure.flatMap((e) => e.because);
    node.replaceChildren(
      h('h3', {}, 'Why it is as it is'),
      h('p', {}, `Written by the ${data.agent} agent. Made from: ${names(data.made_from)}. Used to make: ${names(data.used_to_make)}.`),
      h('p', {}, `Handed to: ${readers.length ? readers.join(', ') : 'no agent on record'}.`),
      h('h3', {}, 'Erasure decisions'),
      said.length ? h('ul', {}, said.map((s) => h('li', {}, s))) : h('p', {}, 'No erasure report names it: nothing has linked it to an erased person.'),
      h('h3', {}, 'Decision traces in Meko around it'),
      data.trace.length
        ? h('ul', {}, data.trace.map((t) => h('li', {}, `${t.agent}: ${t.reasoning || 'no reasoning recorded'}${t.plan.length ? ` Plan: ${t.plan.join('; ')}` : ''}`)))
        : data.unavailable.length ? '' : h('p', {}, 'No conversation turns are on record for it.'),
      ...data.unavailable.map((u) => h('p', {}, `${u}.`)),
    );
  }

  /** What came back for the viewer's own words. */
  tried({ answers, matching, records, closest }) {
    const found = matching > 0 || records.length > 0;
    const verdict = found ? 'Something still holds what you typed.' : 'Nothing that came back holds what you typed.';
    this.announce(verdict);
    return [
      h('h2', {}, verdict),
      h('p', {}, `The searches gave ${plural(answers, 'answer')}; ${matching} of them ${matching === 1 ? 'holds' : 'hold'} your words. ${plural(records.length, 'stored record')} ${records.length === 1 ? 'holds' : 'hold'} them.`),
      records.length > 0 && h('p', {}, records.map((r) => `${r.store} ${shortId(r.id)}`).join(', ')),
      h('p', {}, 'A search by meaning returns its nearest records whatever you ask, so an answer is not a match. This checks the wording you typed, not every way of describing someone.'),
      closest.length > 0 && h('h3', {}, 'The closest answers, as a reader gets them'),
      closest.map((a) => h('p', { class: 'quote' }, a.reader, a.matches ? h('small', {}, ' (holds your words)') : '')),
    ];
  }

  reading(item, model, report, { onPick, onClose }) {
    const byId = new Map(model.items.map((i) => [i.id, i]));
    const link = (id) => (byId.has(id) ? h('button', { type: 'button', class: 'link', onclick: () => onPick(id) }, `${kindOf(byId.get(id)).toLowerCase()} ${shortId(id)}`) : h('span', {}, shortId(id)));
    const list = (ids) => ids.flatMap((id, i) => [i ? ', ' : '', link(id)]);
    const names = item.about.map((s) => model.people.find((p) => p.subject_id === s)?.name ?? 'an erased person');
    const children = model.items.filter((i) => i.parents.includes(item.id)).map((i) => i.id);
    const readers = [...new Set((report ?? []).flatMap((r) => r.exposure.filter((e) => e.item === item.id).map((e) => e.agent)))];
    return [
      h('button', { type: 'button', class: 'close', onclick: onClose }, 'Back'),
      h('h2', {}, kindOf(item)),
      item.state === 'washed'
        ? h('p', {}, 'Deleted. The blank sheet marks where it hung; Meko no longer returns it.')
        : [
            h('h3', {}, 'What Meko actually holds'),
            h('p', { class: 'stored' }, item.stored.length > 420 ? `${item.stored.slice(0, 420)}…` : item.stored),
            h('h3', {}, item.state === 'sealed' ? 'Reader’s view: what a reader gets now' : 'Reader’s view: what a reader gets'),
            h('p', { class: 'quote' }, item.shown || 'Nothing: the key for this draft was destroyed.'),
          ],
      h(
        'dl',
        {},
        [
          ['About', names.length ? names.join(', ') : 'no one declared'],
          ['Written by', item.role === 'brand' ? 'the brand' : `${item.agent} agent`],
          ['Made from', item.parents.length ? list(item.parents) : 'nothing earlier'],
          ['Used to make', children.length ? list(children) : 'nothing'],
          ['Read by', readers.length ? readers.join(', ') : null],
          ['Id', item.id],
        ]
          .filter(([, v]) => v !== null)
          .map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]),
      ),
    ];
  }
}
