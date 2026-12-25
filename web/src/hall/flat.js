// The same room without WebGL: lines of prints as ordinary elements. Same model, same calls.
import { h } from '../dom.js';
import { chipLabel, kindOf, lines, pieces, shortId } from '../model.js';

const SAY = { washed: 'Washed out: deleted', sealed: 'Key destroyed: only ciphertext is left', kept: 'Kept: about many, naming none', review: 'Needs a person', failed: 'Still there' };

export class FlatView {
  constructor(host, clock, { onPick, reduced }) {
    this.behavior = reduced ? 'auto' : 'smooth';
    this.clock = clock;
    this.onPick = onPick;
    this.root = h('div', { class: 'flat' });
    host.replaceChildren(this.root);
    this.cards = new Map();
    this.model = null;
    this.portrait = false;
    this.lens = 'stored';
  }

  card(item, model) {
    const hot = model.hot.includes(item.id);
    const reader = this.lens === 'reader';
    let body = (reader && item.shown) || item.stored;
    if (item.state === 'washed') body = '';
    if (item.state === 'sealed' || body.startsWith('CFENC1:')) body = body.slice(0, 90) + '…';
    const text = h('p', { class: item.state === 'sealed' || body.startsWith('CFENC1:') ? 'cipher' : '' });
    if (reader) {
      let rest = body;
      for (const mark of hot ? model.marks : []) {
        const at = rest.indexOf(mark);
        if (at < 0) continue;
        text.append(rest.slice(0, at), h('mark', {}, mark));
        rest = rest.slice(at + mark.length);
      }
      text.append(rest);
    } else {
      pieces(body).forEach((piece, i) => {
        if (!piece.token) return text.append(piece.text);
        text.append(h('span', { class: `token${piece.subject === model.target ? ' theirs' : ''}` }, chipLabel(piece.token)));
      });
    }
    return h(
      'button',
      { class: `card ${item.state}${hot ? ' hot' : ''}${model.target && !item.about.includes(model.target) ? ' dim' : ''}`, type: 'button', 'data-id': item.id, onclick: () => this.onPick(item.id) },
      h('span', { class: 'card-kind' }, kindOf(item), h('small', {}, reader ? 'Reader’s view' : 'As stored in Meko')),
      text,
      h('span', { class: 'card-foot' }, SAY[item.state] ?? `${item.role === 'brand' ? 'about no one' : `${item.agent} agent`} · ${shortId(item.id)}`),
    );
  }

  setLens(lens) {
    this.lens = lens;
    return this.model ? this.setModel(this.model) : Promise.resolve();
  }

  async trail(ids, onArrive) {
    for (const [i, id] of ids.entries()) {
      onArrive(id, i);
      this.shot({ ids: [id] });
      await this.clock.wait(1);
    }
  }

  develop() {
    return Promise.resolve();
  }

  clearReport() {}

  setModel(model) {
    this.model = model;
    queueMicrotask(() => this.reframe());
    const focused = document.activeElement?.dataset?.id;
    const before = new Set(this.cards.keys());
    this.cards.clear();
    this.root.classList.toggle('safelight', model.safelight);
    this.root.replaceChildren(
      ...lines(model).map(({ key, items }) => {
        const person = model.people.find((p) => p.subject_id === key);
        return h(
          'section',
          { class: `line${key === model.target ? ' target' : ''}` },
          h('h3', {}, person ? (person.name ?? 'Name erased') : 'The team’s shared work'),
          h(
            'div',
            { class: 'pegged' },
            items.map((item) => {
              const node = this.card(item, model);
              if (!before.has(item.id)) node.classList.add('arrive');
              this.cards.set(item.id, node);
              return node;
            }),
          ),
        );
      }),
    );
    if (focused) this.cards.get(focused)?.focus({ preventScroll: true });
    return Promise.resolve();
  }

  shot(spec) {
    const { behavior } = this;
    if (spec.ids) {
      // A shot of several cards goes to the lowest: that is the one the caption would cover.
      const top = (id) => this.cards.get(id)?.offsetTop ?? -1;
      this.focus = spec.ids.reduce((low, id) => (top(id) > top(low) ? id : low));
      this.follow();
    } else if (spec.kind === 'overview' || spec.kind === 'title') {
      this.focus = null;
      this.root.scrollTo({ top: 0, behavior });
    }
    return Promise.resolve();
  }

  reframe() {
    const insets = this.insets();
    this.root.style.padding = `${insets.top + 16}px ${insets.right + 16}px ${insets.bottom + 24}px ${insets.left + 16}px`;
    // So that "in view" means clear of the caption and the buttons, which lie over the scrolling page.
    this.root.style.scrollPaddingBlock = `${insets.top}px ${insets.bottom}px`;
    this.follow();
  }

  /** Bring the card last looked at back into view: the caption over it grows as facts are added. */
  follow() {
    this.cards.get(this.focus)?.scrollIntoView({ block: 'center', behavior: this.behavior });
  }

  volley() {
    return Promise.resolve();
  }

  busy(on) {
    this.root.classList.toggle('busy', on);
  }

  explore(on) {
    // While the viewer is looking around, the page is theirs to scroll.
    if (on) this.focus = null;
  }
  nudge() {}
  render() {}
  destroy() {
    this.root.remove();
  }
}
