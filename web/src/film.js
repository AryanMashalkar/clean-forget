// Runs the scenes in order, with pause, next, replay and skip. A failed call stops and offers a retry.
import { emptyModel } from './model.js';
import { scenes } from './story.js';

export class Film {
  constructor(ctx) {
    this.ctx = ctx;
    this.index = 0;
    this.run = 0;
    this.playing = false;
    this.acting = false;
  }

  async start(from = 0, subject, keep = false) {
    const run = ++this.run;
    const ctx = this.ctx;
    ctx.clock.rush(false);
    ctx.clock.paused = false;
    this.playing = true;
    if (from === 0 && !keep) Object.assign(ctx, { memo: {}, data: {}, snapshots: [] });
    ctx.subject = subject ?? ctx.hall.people[0].subject_id;
    for (let i = from; i < scenes.length; i++) {
      const scene = scenes[i];
      this.index = i;
      ctx.onScene(i);
      if (scene.act && ctx.data[scene.name] === undefined) {
        this.acting = true;
        ctx.onScene(i);
        const data = await ctx.attempt(() => scene.act(ctx));
        if (run !== this.run) return;
        this.acting = false;
        if (data === null) return this.stop();
        ctx.data[scene.name] = data;
        ctx.onScene(i);
      }
      ctx.snapshots[i] = ctx.model;
      const outcome = await scene.play(ctx, ctx.data[scene.name]);
      if (run !== this.run) return;
      if (outcome === 'stop') return this.stop();
      await ctx.clock.wait(scene.dwell);
      if (run !== this.run) return;
      ctx.clock.rush(false);
    }
    this.playing = false;
    ctx.onScene(this.index);
  }

  /** Let the running scene finish at once, and forget it. */
  async halt() {
    this.run++;
    this.ctx.ui.settleError();
    this.ctx.ui.cancelAsk();
    this.ctx.ui.clearProof();
    this.ctx.view.clearProof?.();
    this.ctx.view.stage?.(null);
    this.ctx.clock.rush(true);
    await new Promise((r) => setTimeout(r, 30));
    this.ctx.clock.rush(false);
    this.acting = false;
    this.playing = false;
  }

  next() {
    if (this.acting) return;
    this.ctx.ui.clearProof();
    this.ctx.ui.cancelAsk();
    this.ctx.clock.rush(true);
  }

  async replay() {
    if (this.acting) return;
    const i = this.index;
    await this.halt();
    const { ctx } = this;
    ctx.ui.closePanel();
    if (ctx.snapshots[i]) ctx.apply(ctx.snapshots[i]);
    return this.start(i, ctx.subject, true);
  }

  async restart() {
    await this.halt();
    this.ctx.apply(emptyModel());
    return this.start(0);
  }

  stop() {
    this.playing = false;
    this.ctx.view.busy(false);
    this.ctx.stopped();
  }
}
