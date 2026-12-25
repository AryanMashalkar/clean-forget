// Every surface in the room is painted on a canvas. Stored text only ever goes through fillText.
import { chipLabel, kindOf, pieces, shortId } from '../model.js';
import { rng, specimen } from './botanic.js';

export const INK = '#0e2d57';
export const CHALK = '#eef1ec';
export const AMBER = '#ffae2b';
export const BLUE = '#15498a';
export const BODY = '"IM Fell English", serif';
export const DATA = '"Atkinson Hyperlegible", sans-serif';
export const MONO = '"Atkinson Hyperlegible Mono", monospace';

export const loadFonts = () =>
  Promise.all(
    [`40px ${BODY}`, `italic 40px ${BODY}`, '60px "IM Fell DW Pica"', `24px ${DATA}`, `bold 24px ${DATA}`, `24px ${MONO}`].map((f) => document.fonts.load(f)),
  );

export function canvas(w, h) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  return [c, c.getContext('2d')];
}

export function wrap(g, text, width, max) {
  const out = [];
  let line = '';
  for (let word of String(text).split(/\s+/).filter(Boolean)) {
    while (g.measureText(word).width > width) {
      let cut = word.length;
      while (cut > 1 && g.measureText(word.slice(0, cut)).width > width) cut--;
      if (line) out.push(line);
      out.push(word.slice(0, cut));
      line = '';
      word = word.slice(cut);
    }
    const next = line ? `${line} ${word}` : word;
    if (g.measureText(next).width > width && line) {
      out.push(line);
      line = word;
    } else line = next;
  }
  if (line) out.push(line);
  if (out.length > max) {
    out.length = max;
    out[max - 1] = `${out[max - 1].replace(/.{2}$/, '')}…`;
  }
  return out;
}

// A sheet of rag paper with a torn (deckled) edge.
function paper(g, w, h, r) {
  g.clearRect(0, 0, w, h);
  g.beginPath();
  const jag = () => r() * 5;
  g.moveTo(6 + jag(), 6 + jag());
  for (let x = 20; x < w - 6; x += 14) g.lineTo(x, 3 + jag());
  for (let y = 20; y < h - 6; y += 14) g.lineTo(w - 3 - jag(), y);
  for (let x = w - 20; x > 6; x -= 14) g.lineTo(x, h - 3 - jag());
  for (let y = h - 20; y > 6; y -= 14) g.lineTo(3 + jag(), y);
  g.closePath();
  g.fillStyle = CHALK;
  g.fill();
  g.save();
  g.clip();
  for (let i = 0; i < 900; i++) {
    g.fillStyle = r() < 0.5 ? 'rgba(14,45,87,0.05)' : 'rgba(255,255,255,0.5)';
    g.fillRect(r() * w, r() * h, 2, 1 + r() * 2);
  }
}

// Hand-brushed emulsion: the ragged blue edge every sun print has.
function emulsion(g, r, x, y, w, h) {
  const grad = g.createLinearGradient(x, y, x + w, y + h);
  grad.addColorStop(0, '#1b5598');
  grad.addColorStop(0.55, BLUE);
  grad.addColorStop(1, '#0c3263');
  g.fillStyle = grad;
  g.fillRect(x + 8, y + 8, w - 16, h - 16);
  g.strokeStyle = BLUE;
  g.lineCap = 'round';
  for (let i = 0; i < 46; i++) {
    g.globalAlpha = 0.25 + r() * 0.55;
    g.lineWidth = 4 + r() * 12;
    const along = i % 4;
    const t = r();
    g.beginPath();
    if (along < 2) {
      const yy = along ? y + h - 9 : y + 9;
      g.moveTo(x + t * w * 0.6, yy + (r() - 0.5) * 9);
      g.lineTo(x + t * w * 0.6 + w * 0.4 * r() + 20, yy + (r() - 0.5) * 9);
    } else {
      const xx = along === 2 ? x + 9 : x + w - 9;
      g.moveTo(xx + (r() - 0.5) * 9, y + t * h * 0.6);
      g.lineTo(xx + (r() - 0.5) * 9, y + t * h * 0.6 + h * 0.4 * r());
    }
    g.stroke();
  }
  g.globalAlpha = 1;
}

const chipFont = (size) => `bold ${Math.round(size * 0.68)}px ${MONO}`;

/** Text as runs: plain words, and the stand-in tokens drawn as chips. Lines of [run, width]. */
function compose(g, text, width, size) {
  g.font = `${size}px ${BODY}`;
  const space = g.measureText(' ').width;
  const runs = [];
  for (const piece of pieces(text)) {
    if (piece.token) {
      g.font = chipFont(size);
      runs.push({ ...piece, label: chipLabel(piece.token), w: g.measureText(chipLabel(piece.token)).width + 16, glue: piece.glue });
      continue;
    }
    g.font = `${size}px ${BODY}`;
    piece.text.split(/(\s+)/).forEach((word, i) => {
      if (!word.trim()) return;
      // A word too wide for the sheet is cut, so that nothing is ever drawn off the paper.
      const glue = i === 0 && piece.glue && !/^\s/.test(piece.text);
      wrap(g, word, width, Infinity).forEach((part, j) => runs.push({ text: part, w: g.measureText(part).width, glue: glue && j === 0 }));
    });
  }
  const lines = [[]];
  let used = 0;
  for (const run of runs) {
    const gap = used && !run.glue ? space : 0;
    if (used && used + gap + run.w > width) {
      lines.push([]);
      used = 0;
    }
    run.x = used ? used + (run.glue ? 0 : space) : 0;
    used = run.x + run.w;
    lines.at(-1).push(run);
  }
  return lines;
}

function writeRuns(g, line, x, y, size, marks, target) {
  for (const run of line) {
    if (run.token) {
      const hot = target && run.subject === target;
      g.fillStyle = hot ? AMBER : INK;
      g.fillRect(x + run.x, y - size * 0.78, run.w, size * 0.98);
      g.fillStyle = hot ? '#1d1200' : CHALK;
      g.font = chipFont(size);
      g.fillText(run.label, x + run.x + 8, y - size * 0.1);
      continue;
    }
    g.font = `${size}px ${BODY}`;
    for (const mark of marks) {
      const at = run.text.indexOf(mark.split(' ')[0]);
      if (at < 0) continue;
      g.fillStyle = AMBER;
      g.fillRect(x + run.x - 3, y - size * 0.8, run.w + 6, size * 1.05);
    }
    g.fillStyle = INK;
    g.fillText(run.text, x + run.x, y);
  }
}

function stamp(g, text, sub, color) {
  g.save();
  g.translate(256, 560);
  g.rotate(-0.07);
  g.fillStyle = CHALK;
  g.globalAlpha = 0.95;
  g.fillRect(-214, -46, 428, 96);
  g.globalAlpha = 1;
  g.strokeStyle = g.fillStyle = color;
  g.lineWidth = 5;
  g.strokeRect(-214, -46, 428, 96);
  g.textAlign = 'center';
  g.font = `44px ${BODY}`;
  g.fillText(text, 0, 2);
  g.font = `22px ${DATA}`;
  g.fillText(sub, 0, 34);
  g.restore();
}

export const PRINT_PX = [512, 672];

/** lens 'stored': what Meko holds. lens 'reader': what a reader with the vault is given.
 * marks: the erased person's identifiers (reader's view); target: their subject id (their tokens). */
export function drawPrint(g, item, { marks = [], target = null, lens = 'stored' } = {}) {
  const [w, h] = PRINT_PX;
  const r = rng(item.id);
  g.textAlign = 'left';
  g.textBaseline = 'alphabetic';
  g.save();
  paper(g, w, h, r);
  if (item.state === 'washed') {
    for (let i = 0; i < 7; i++) {
      const x = 80 + r() * 350;
      const y = 80 + r() * 480;
      const size = 50 + r() * 110;
      const stain = g.createRadialGradient(x, y, 0, x, y, size);
      stain.addColorStop(0, 'rgba(21,73,138,0.13)');
      stain.addColorStop(0.8, 'rgba(21,73,138,0.07)');
      stain.addColorStop(1, 'rgba(21,73,138,0)');
      g.fillStyle = stain;
      g.fillRect(0, 0, w, h);
    }
    g.textAlign = 'center';
    g.fillStyle = '#3d5d86';
    g.font = `italic 70px ${BODY}`;
    g.fillText('washed out', w / 2, h / 2);
    g.font = `30px ${DATA}`;
    g.fillText(`${kindOf(item).toLowerCase()} ${shortId(item.id)} deleted`, w / 2, h / 2 + 56);
  } else if (item.state === 'sealed') {
    emulsion(g, r, 24, 24, w - 48, h - 48);
    g.fillStyle = 'rgba(238,241,236,0.55)';
    g.font = `23px ${MONO}`;
    const cipher = item.stored.replace(/^CFENC1:/, '');
    for (let i = 0; i < 11; i++) g.fillText(cipher.slice((i * 27) % Math.max(cipher.length - 27, 1)).slice(0, 28), 50, 226 + i * 33, w - 100);
    g.fillStyle = CHALK;
    g.font = `66px ${BODY}`;
    g.fillText('Key destroyed', 48, 100);
    g.font = `bold 28px ${DATA}`;
    g.fillText(lens === 'reader' ? 'A reader gets nothing' : 'Only ciphertext is left', 48, 146);
  } else {
    const reader = lens === 'reader';
    // The reader's view is exposed the other way round, so that nobody takes it for what is stored.
    if (!reader) emulsion(g, r, 24, 24, w - 48, 190);
    specimen(g, item.id, 270, 36, 200, 120, reader ? 'rgba(21,73,138,0.35)' : 'rgba(238,244,248,0.75)');
    g.fillStyle = reader ? INK : CHALK;
    g.font = `italic 56px ${BODY}`;
    g.fillText(kindOf(item), 46, 96, w - 92);
    g.fillStyle = reader ? INK : CHALK;
    g.font = `bold 27px ${DATA}`;
    g.fillText(reader ? 'READER’S VIEW · vault' : 'AS STORED IN MEKO', 48, 190);
    if (reader) {
      g.strokeStyle = INK;
      g.lineWidth = 8;
      g.setLineDash([22, 12]);
      g.strokeRect(22, 22, w - 44, 188);
      g.setLineDash([]);
    }
    const cipher = !reader && item.stored.startsWith('CFENC1:');
    // As large as the words allow: the film has to be readable from across a room.
    // A stamp takes the foot of the sheet, so a stamped print keeps its words above it.
    const [top, room] = [224, ['kept', 'review', 'failed'].includes(item.state) ? 280 : 385];
    if (cipher) {
      g.fillStyle = INK;
      g.font = `30px ${MONO}`;
      const body = item.stored.replace(/^CFENC1:/, '');
      for (let i = 0; i < 9; i++) g.fillText(body.slice(i * 22, i * 22 + 22), 42, top + 44 + i * 37, w - 84);
    } else {
      const text = (reader ? item.shown : item.stored) || item.stored;
      let size = 60;
      let lines;
      do lines = compose(g, text, w - 80, size);
      while (lines.length * size * 1.18 > room && (size -= 4) >= 36);
      size = Math.max(size, 36);
      lines = compose(g, text, w - 80, size);
      const max = Math.floor(room / (size * 1.18));
      if (lines.length > max) {
        lines.length = max;
        lines.at(-1).push({ text: '…', x: lines.at(-1).at(-1).x + lines.at(-1).at(-1).w + 4, w: 20 });
      }
      lines.forEach((line, i) => writeRuns(g, line, 40, top + size + i * size * 1.18, size, reader ? marks : [], target));
    }
    g.fillStyle = '#3d5d86';
    g.font = `26px ${DATA}`;
    g.fillText(item.role === 'brand' ? 'about no one' : cipher ? 'encrypted, own key' : `${item.agent} agent`, 40, h - 30);
    g.textAlign = 'right';
    g.fillText(shortId(item.id), w - 40, h - 30);
    if (item.state === 'kept') stamp(g, 'Kept', 'a lesson about many, naming none', INK);
    if (item.state === 'review') stamp(g, 'Needs a person', 'waiting for a decision', '#8a4b00');
    if (item.state === 'failed') stamp(g, 'Still there', 'the eraser could not remove it', '#a3271a');
  }
  g.restore();
}

export const PROOF_PX = [800, 720];

/** One figure from the attacker's probes, large, on a sun print of its own. */
export function drawProof(g, lead, n, rest, before) {
  const [w, h] = PROOF_PX;
  const r = rng(`${lead}${n}`);
  paper(g, w, h, r);
  emulsion(g, r, 26, 26, w - 52, h - 52);
  g.textAlign = 'center';
  g.textBaseline = 'alphabetic';
  g.fillStyle = CHALK;
  g.font = `48px ${BODY}`;
  wrap(g, lead, w - 120, 2).forEach((line, i) => g.fillText(line, w / 2, 108 + i * 56));
  g.fillStyle = before ? AMBER : CHALK;
  g.font = `bold 390px ${DATA}`;
  g.fillText(String(n), w / 2, 540);
  g.fillStyle = CHALK;
  g.font = `60px ${BODY}`;
  g.fillText(rest, w / 2, 645, w - 100);
}

export const REPORT_PX = [768, 1000];

/** The sealed report as a large sun print. Every figure comes from the report and the attacker's probes. */
export function drawReport(g, report, proof) {
  const [w, h] = REPORT_PX;
  const r = rng(report.hash);
  paper(g, w, h, r);
  emulsion(g, r, 30, 30, w - 60, h - 60);
  specimen(g, report.hash, 470, 60, 250, 330, 'rgba(238,244,248,0.35)');
  specimen(g, report.prev_hash, 40, 720, 190, 250, 'rgba(238,244,248,0.28)');
  g.textAlign = 'left';
  g.textBaseline = 'alphabetic';
  g.fillStyle = CHALK;
  const words = { complete: 'Forgotten', needs_review: 'Not finished', incomplete: 'Incomplete' };
  g.font = `128px ${BODY}`;
  g.fillText(words[report.status] ?? report.status, 70, 180, w - 140);
  g.font = `italic 40px ${BODY}`;
  g.fillText(`one synthetic customer, ${report.subject.slice(0, 8)}`, 72, 244);
  const count = (...actions) => report.found.filter((f) => actions.includes(f.action)).length;
  const rows = [
    ['traces found', report.found.length],
    ['deleted from Meko', count('deleted', 'rewritten')],
    ['ciphertext, key destroyed', count('shredded (encrypted)')],
    proof && ['answers leading to them, before', proof.before],
    proof && ['answers leading to them, after', proof.after],
  ].filter(Boolean);
  rows.forEach(([label, value], i) => {
    const y = 360 + i * 84;
    g.font = `38px ${BODY}`;
    g.fillStyle = CHALK;
    g.fillText(label, 72, y);
    g.textAlign = 'right';
    g.font = `bold 56px ${DATA}`;
    g.fillText(String(value), w - 72, y + 4);
    g.textAlign = 'left';
    g.fillStyle = 'rgba(238,241,236,0.35)';
    g.fillRect(72, y + 24, w - 144, 2);
  });
  g.fillStyle = CHALK;
  g.font = `bold 28px ${DATA}`;
  g.fillText('seal', 72, 808);
  g.font = `31px ${MONO}`;
  g.fillText(report.hash.slice(0, 32), 72, 850, w - 144);
  g.fillText(report.hash.slice(32, 64), 72, 890, w - 144);
  g.font = `24px ${MONO}`;
  g.fillText(`follows ${report.prev_hash.slice(0, 24)}…`, 72, 932, w - 144);
}

export function drawSlip(g, query) {
  g.fillStyle = CHALK;
  g.fillRect(0, 0, 512, 112);
  g.strokeStyle = INK;
  g.lineWidth = 6;
  g.strokeRect(8, 8, 496, 96);
  g.fillStyle = INK;
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.font = `44px ${MONO}`;
  g.fillText(`${query}?`, 256, 58, 470);
}

export function drawTag(g, name, erased, hot) {
  const [w, h] = [640, 128];
  g.clearRect(0, 0, w, h);
  g.fillStyle = hot ? AMBER : CHALK;
  g.beginPath();
  g.moveTo(34, 6);
  g.lineTo(w - 6, 6);
  g.lineTo(w - 6, h - 6);
  g.lineTo(34, h - 6);
  g.lineTo(6, h / 2);
  g.closePath();
  g.fill();
  g.fillStyle = hot ? '#1d1200' : INK;
  g.textBaseline = 'middle';
  g.textAlign = 'center';
  let size = 76;
  do g.font = `${erased ? 'italic ' : ''}${size}px ${BODY}`;
  while (g.measureText(name).width > w - 90 && (size -= 3) > 30);
  g.fillText(name, w / 2 + 12, h / 2 + 4);
}

/** The far wall: tall arched windows, the sun that makes the prints. */
export function wallTexture() {
  const [c, g] = canvas(2048, 1024);
  const bg = g.createLinearGradient(0, 0, 0, 1024);
  bg.addColorStop(0, '#0b2a52');
  bg.addColorStop(1, '#123f76');
  g.fillStyle = bg;
  g.fillRect(0, 0, 2048, 1024);
  for (let i = 0; i < 6; i++) {
    const x = 150 + i * 320;
    const arch = () => {
      g.beginPath();
      g.moveTo(x, 900);
      g.lineTo(x, 300);
      g.arc(x + 80, 300, 80, Math.PI, 0);
      g.lineTo(x + 160, 900);
      g.closePath();
    };
    const light = g.createLinearGradient(0, 220, 0, 900);
    light.addColorStop(0, '#cfe4f6');
    light.addColorStop(0.5, '#6fa3d6');
    light.addColorStop(1, '#2c66a8');
    g.save();
    g.shadowColor = '#6fa3d6';
    g.shadowBlur = 70;
    g.fillStyle = light;
    arch();
    g.fill();
    g.restore();
    g.strokeStyle = '#0b2a52';
    g.lineWidth = 9;
    arch();
    g.stroke();
    g.lineWidth = 6;
    g.beginPath();
    g.moveTo(x + 80, 220);
    g.lineTo(x + 80, 900);
    for (let y = 300; y < 900; y += 100) {
      g.moveTo(x, y);
      g.lineTo(x + 160, y);
    }
    g.stroke();
    g.fillStyle = '#2a5a94';
    g.fillRect(x - 24, 900, 208, 18);
  }
  return c;
}

/** Large exposed specimens for the side walls. */
export function plateTexture(seed) {
  const [c, g] = canvas(384, 512);
  g.fillStyle = '#17508f';
  g.fillRect(0, 0, 384, 512);
  specimen(g, seed, 30, 30, 324, 430, 'rgba(206,228,246,0.6)');
  g.strokeStyle = 'rgba(206,228,246,0.35)';
  g.lineWidth = 10;
  g.strokeRect(10, 10, 364, 492);
  return c;
}

export function floorTexture() {
  const [c, g] = canvas(512, 512);
  const r = rng('floor');
  for (let x = 0; x < 4; x++)
    for (let y = 0; y < 4; y++) {
      g.fillStyle = `hsl(213 66% ${14 + r() * 4}%)`;
      g.fillRect(x * 128, y * 128, 128, 128);
    }
  g.strokeStyle = 'rgba(150,190,235,0.16)';
  g.lineWidth = 3;
  for (let i = 0; i <= 512; i += 128) g.strokeRect(i, -4, 0.1, 520), g.strokeRect(-4, i, 520, 0.1);
  return c;
}
