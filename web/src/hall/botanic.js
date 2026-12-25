// White plant silhouettes in the manner of Anna Atkins' cyanotypes, drawn from a seed (an item's id).
export function rng(seed) {
  let h = 2166136261;
  for (const c of String(seed)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    return ((h ^= h >>> 16) >>> 0) / 4294967296;
  };
}

function leaf(g, x, y, angle, length, width) {
  g.save();
  g.translate(x, y);
  g.rotate(angle);
  g.beginPath();
  g.moveTo(0, 0);
  g.quadraticCurveTo(length * 0.45, -width, length, 0);
  g.quadraticCurveTo(length * 0.45, width, 0, 0);
  g.fill();
  g.restore();
}

function fern(g, r, x, y, angle, length) {
  let px = x;
  let py = y;
  const bend = (r() - 0.5) * 0.09;
  const steps = 15;
  for (let i = 0; i < steps; i++) {
    const t = i / steps;
    angle += bend;
    const nx = px + (Math.cos(angle) * length) / steps;
    const ny = py + (Math.sin(angle) * length) / steps;
    g.lineWidth = length * 0.012 * (1 - t) + 0.6;
    g.beginPath();
    g.moveTo(px, py);
    g.lineTo(nx, ny);
    g.stroke();
    const size = length * 0.24 * (1 - t * 0.85) * (0.8 + r() * 0.4);
    for (const side of [-1, 1]) leaf(g, nx, ny, angle + side * (0.95 + r() * 0.3), size, size * 0.2);
    px = nx;
    py = ny;
  }
}

function weed(g, r, x, y, angle, length, depth) {
  if (depth === 0 || length < 3) return;
  const nx = x + Math.cos(angle) * length;
  const ny = y + Math.sin(angle) * length;
  g.lineWidth = depth * 0.75;
  g.beginPath();
  g.moveTo(x, y);
  g.quadraticCurveTo((x + nx) / 2 + (r() - 0.5) * length * 0.7, (y + ny) / 2, nx, ny);
  g.stroke();
  if (depth === 1) leaf(g, nx, ny, angle, length * 0.5, length * 0.16);
  const forks = r() < 0.3 ? 3 : 2;
  for (let i = 0; i < forks; i++) weed(g, r, nx, ny, angle + (i - (forks - 1) / 2) * 0.6 + (r() - 0.5) * 0.3, length * (0.7 + r() * 0.14), depth - 1);
}

/** Draw one specimen rooted near the bottom of the box. */
export function specimen(g, seed, x, y, w, h, color = 'rgba(238,244,248,0.9)') {
  const r = rng(seed);
  g.save();
  g.beginPath();
  g.rect(x, y, w, h);
  g.clip();
  g.fillStyle = g.strokeStyle = color;
  g.lineCap = 'round';
  const kind = Math.floor(r() * 3);
  if (kind === 0) fern(g, r, x + w * (0.45 + r() * 0.2), y + h * 0.98, -Math.PI / 2 + (r() - 0.5) * 0.5, h * 0.9);
  else if (kind === 1) weed(g, r, x + w * 0.55, y + h, -Math.PI / 2 + (r() - 0.5) * 0.3, h * 0.24, 6);
  else for (let i = -1; i <= 1; i++) fern(g, r, x + w * 0.55, y + h * 1.02, -Math.PI / 2 + i * 0.55 + (r() - 0.5) * 0.2, h * (0.62 + r() * 0.22));
  g.restore();
}
