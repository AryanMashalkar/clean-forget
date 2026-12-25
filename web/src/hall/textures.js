// Every surface in the room is painted on a canvas. Stored text only ever goes through fillText.
import { kindOf, shortId } from '../model.js';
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

function marked(g, line, x, y, marks, size) {
  for (const mark of marks) {
    const at = line.indexOf(mark);
    if (at < 0) continue;
    g.fillStyle = AMBER;
    g.fillRect(x + g.measureText(line.slice(0, at)).width - 3, y - size * 0.8, g.measureText(mark).width + 6, size * 1.05);
  }
  g.fillStyle = INK;
  g.fillText(line, x, y);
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

/** marks: identifier strings of the person being erased, highlighted where they appear. */
export function drawPrint(g, item, marks = []) {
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
    g.font = `italic 54px ${BODY}`;
    g.fillText('washed out', w / 2, h / 2);
    g.font = `26px ${DATA}`;
    g.fillText(`${kindOf(item).toLowerCase()} ${shortId(item.id)} deleted`, w / 2, h / 2 + 48);
  } else if (item.state === 'sealed') {
    emulsion(g, r, 24, 24, w - 48, h - 48);
    g.fillStyle = 'rgba(238,241,236,0.62)';
    g.font = `23px ${MONO}`;
    const cipher = item.stored.replace(/^CFENC1:/, '');
    for (let i = 0; i < 12; i++) g.fillText(cipher.slice((i * 27) % Math.max(cipher.length - 27, 1)).slice(0, 28), 50, 190 + i * 33, w - 100);
    g.fillStyle = CHALK;
    g.font = `52px ${BODY}`;
    g.fillText('Key destroyed', 48, 92);
    g.font = `26px ${DATA}`;
    g.fillText('Only ciphertext is left', 48, 132);
  } else {
    emulsion(g, r, 24, 24, w - 48, 180);
    specimen(g, item.id, 200, 34, 270, 162);
    g.fillStyle = CHALK;
    g.font = `italic 50px ${BODY}`;
    const [first, ...rest] = kindOf(item).split(' ');
    g.fillText(first, 48, 92);
    if (rest.length) g.fillText(rest.join(' '), 48, 140);
    // As large as the words allow: the film has to be readable from across a room.
    // A stamp takes the foot of the sheet, so a stamped print keeps its words above it.
    const [top, room] = [218, ['kept', 'review', 'failed'].includes(item.state) ? 285 : 390];
    let size = 60;
    let text;
    do {
      g.font = `${size}px ${BODY}`;
      text = wrap(g, item.shown || item.stored, w - 80, Infinity);
    } while (text.length * size * 1.16 > room && (size -= 4) >= 36);
    size = Math.max(size, 36);
    g.font = `${size}px ${BODY}`;
    wrap(g, item.shown || item.stored, w - 80, Math.floor(room / (size * 1.16))).forEach((line, i) => marked(g, line, 40, top + size + i * size * 1.16, marks, size));
    g.fillStyle = '#3d5d86';
    g.font = `24px ${DATA}`;
    g.fillText(item.role === 'brand' ? 'about no one' : `${item.agent} agent`, 40, h - 30);
    g.textAlign = 'right';
    g.fillText(shortId(item.id), w - 40, h - 30);
    if (item.state === 'kept') stamp(g, 'Kept', 'a lesson about many, naming none', INK);
    if (item.state === 'review') stamp(g, 'Needs a person', 'waiting for a decision', '#8a4b00');
    if (item.state === 'failed') stamp(g, 'Still there', 'the eraser could not remove it', '#a3271a');
  }
  g.restore();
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
