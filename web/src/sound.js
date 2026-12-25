// Small synthesised sounds. Off until asked for; no audio files.
let ctx = null;
export let enabled = false;

export function toggle() {
  enabled = !enabled;
  if (enabled) ctx ??= new AudioContext();
  ctx?.resume();
  return enabled;
}

function tone(freq, end, seconds, gain, type = 'sine', delay = 0) {
  if (!enabled || !ctx) return;
  const at = ctx.currentTime + delay;
  const osc = ctx.createOscillator();
  const amp = ctx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, at);
  osc.frequency.exponentialRampToValueAtTime(end, at + seconds);
  amp.gain.setValueAtTime(0.0001, at);
  amp.gain.exponentialRampToValueAtTime(gain, at + 0.012);
  amp.gain.exponentialRampToValueAtTime(0.0001, at + seconds);
  osc.connect(amp).connect(ctx.destination);
  osc.start(at);
  osc.stop(at + seconds + 0.05);
}

export const drop = () => tone(900, 320, 0.28, 0.12);
export const peg = () => tone(240, 150, 0.09, 0.08, 'triangle');
export const chime = () => [523, 784, 1047].forEach((f, i) => tone(f, f * 0.995, 1.4, 0.06, 'sine', i * 0.16));
export const knock = () => tone(130, 70, 0.3, 0.14, 'triangle');

/** Water: a short breath of filtered noise. */
export function water(seconds = 2.4, gain = 0.09) {
  if (!enabled || !ctx) return;
  const buffer = ctx.createBuffer(1, ctx.sampleRate * seconds, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  const filter = ctx.createBiquadFilter();
  filter.type = 'bandpass';
  filter.frequency.setValueAtTime(380, ctx.currentTime);
  filter.frequency.linearRampToValueAtTime(1400, ctx.currentTime + seconds);
  const amp = ctx.createGain();
  amp.gain.setValueAtTime(0.0001, ctx.currentTime);
  amp.gain.exponentialRampToValueAtTime(gain, ctx.currentTime + seconds * 0.35);
  amp.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + seconds);
  source.connect(filter).connect(amp).connect(ctx.destination);
  source.start();
}
