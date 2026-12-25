// Where each line and print hangs. Wide screens get two columns of lines; phones get one.
import { lines } from './model.js';

export const PRINT = { w: 1.45, h: 1.9 };
const STEP = 1.62;
const RISE = 2.55;

export function layout(model, portrait) {
  const all = lines(model);
  const prints = new Map();
  const rows = [];
  let level = 0;
  const hang = (key, items, cx, perLine) => {
    const width = perLine * STEP;
    const chunks = [];
    for (let i = 0; i === 0 || i < items.length; i += perLine) chunks.push(items.slice(i, i + perLine));
    chunks.forEach((chunk, c) => {
      const y = 2.62 + (level + c) * RISE;
      // Lines stand well apart in depth, and the right of each pair hangs further back.
      const z = -(level + c) * (portrait ? 0.9 : 2.5) - (!portrait && cx > 0 ? 1.3 : 0);
      rows.push({ key, x: cx, y, z, width, tag: c === 0 });
      chunk.forEach((item, i) => prints.set(item.id, [cx + (i - (chunk.length - 1) / 2) * STEP, y - 0.06, z]));
    });
    return chunks.length;
  };
  const people = all.filter((l) => l.key !== 'team');
  const team = all.find((l) => l.key === 'team');
  // Lines go two abreast; on a phone each holds two prints before it wraps.
  const perPerson = portrait ? 2 : 4;
  const offset = ((perPerson + (portrait ? 0.1 : 0.4)) * STEP) / 2;
  for (let i = 0; i < people.length; i += 2) {
    const used = people.slice(i, i + 2).map((line, side) => hang(line.key, line.items, side ? offset : -offset, perPerson));
    level += Math.max(...used);
  }
  level += hang(team.key, team.items, 0, portrait ? 4 : 8);
  return { prints, rows, bounds: boundsOf(rows) };
}

function boundsOf(rows) {
  const left = Math.min(...rows.map((r) => r.x - r.width / 2));
  const right = Math.max(...rows.map((r) => r.x + r.width / 2));
  const top = Math.max(...rows.map((r) => r.y)) + 0.55;
  return { min: [left, 0, Math.min(...rows.map((r) => r.z))], max: [right, top, 0] };
}
