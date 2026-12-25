# Design: the wash room

Forgetting one person, staged as something you can watch: shared memory is a hall of sun prints pegged on
lines over a water trough. Brief and rubric: [FRONTEND.md](FRONTEND.md).

## World

- **Source:** Anna Atkins' cyanotypes of British algae (from 1843). Sun exposes a print; water finishes it.
  Here water takes a record away.
- **Ground** Prussian blue `#0d3363`, deepening to `#07213f` under text. **Paper** chalk `#eef1ec`.
  **Ink** `#0e2d57`. **Safelight amber** `#ffae2b` marks only the person being erased (and the armed erase
  button). No other accent; failure is a brick `#a3271a` stamp on paper.
- **Prints:** torn paper edge, hand-brushed blue emulsion, a white plant drawn from the record's id, then
  the record's text. **Threads** between prints are lineage rows from the database. **Pegs** and name tags
  turn amber for the person asking.
- **States:** hung, found (amber edge), washed (blank, stays on the line), ciphertext (key destroyed),
  kept / needs a person / still there (stamps).

## Type

| Face | Use | Why |
| --- | --- | --- |
| IM Fell DW Pica | title, headings | A 17th-century fount that Victorian printers revived in the 1840s, the decade of Atkins' book |
| IM Fell English | captions, print text | Same family, readable at print size |
| Atkinson Hyperlegible (+ Mono) | controls, facts, hashes, tokens | Drawn for low-vision legibility, which text over a 3D scene needs |

All self-hosted from `@fontsource` (SIL OFL).

## Motion

One authored moment: the wash. Pages leave their line, float in the trough in front of the camera, and the
ink leaves them one by one. Everything else supports it: prints drop onto pegs, threads draw from source to
derived record, paper slips carry the attacker's real queries, the camera holds with a slow lateral drift.
Entrances ease out; travel eases in and out. With reduced motion there are cuts, no drift and no flights,
with the same captions and controls.

## Truth rules

Every print, name, thread, count, probe, status and hash comes from a backend reply. The page writes the
synthetic notes it sends; it never writes what comes back. The wash replays a report that has already run,
and the caption checks storage again before saying a record is gone.

## Layout

Wide: lines two abreast, the team's line at the back. Under about 0.9:1: two prints per line, and the camera
visits each find in turn. No WebGL (or "Flat view"): the same lines as ordinary buttons.

## Assets and provenance

No image, model or audio files ship. Every texture is painted on a canvas at run time by
`web/src/hall/textures.js` and `botanic.js`; sounds are synthesised by `sound.js` and are off by default.
The favicon is an inline SVG written for this project.
