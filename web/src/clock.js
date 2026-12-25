// One clock for every animation and pause between captions, so that pause and "next" act on all of it.
export const ease = {
  inOut: (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2),
  out: (t) => 1 - (1 - t) ** 4,
  linear: (t) => t,
};

export class Clock {
  constructor() {
    this.jobs = new Set();
    this.paused = false;
    this.now = 0;
    this.rushing = false;
  }

  tween(seconds, apply = () => {}, curve = ease.inOut, delay = 0) {
    if (this.rushing || seconds + delay <= 0) {
      apply(1);
      return Promise.resolve();
    }
    return new Promise((done) => this.jobs.add({ at: -delay, seconds, apply, curve, done }));
  }

  wait(seconds) {
    return this.tween(seconds, () => {}, ease.linear);
  }

  update(dt) {
    if (this.paused) return false;
    this.now += dt;
    for (const job of [...this.jobs]) {
      job.at += dt;
      if (job.at < 0) continue;
      const t = job.seconds > 0 ? Math.min(1, job.at / job.seconds) : 1;
      job.apply(job.curve(t));
      if (t === 1) {
        this.jobs.delete(job);
        job.done();
      }
    }
    return true;
  }

  /** Finish everything in flight and let what follows finish at once, until rush(false). */
  rush(on) {
    this.rushing = on;
    if (!on) return;
    this.paused = false;
    for (const job of [...this.jobs]) {
      this.jobs.delete(job);
      job.apply(1);
      job.done();
    }
  }
}
