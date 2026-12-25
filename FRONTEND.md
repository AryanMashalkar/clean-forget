# Surface brief: the web app (mode: Experience, with Operate rules for controls and report)

## Direction contract
THESIS: Forgetting one person is a physical event you can watch and check. No dashboard of cards, no chat box.
OWN-WORLD: "The wash room". Shared memory is a tall 3D hall of cyanotype prints (after Anna Atkins' 1840s sun prints) pegged on lines above a water trough. Saturated Prussian blue ground, chalk-white paper, one safelight amber reserved for the person being erased. Threads between prints are lineage. NOT near-black with neon glow, no purple gradients, no glass panels, no particle-sphere "AI" visuals.
STORY: agents remember customers together; one asks to be forgotten; every trace is found (including copies and summaries), washed out or sent to a person for review; an attacker tries to get it back; a sealed report develops.
FIRST VIEWPORT: the 3D hall fills the screen, camera slowly moving; the product name and one plain sentence; one primary action ("Run the story") and a second way in ("Explore"). Which customers exist is readable in the scene.
FORM: a directed film with chapters driven by real API responses (seed, remember, campaign, erasure request, find, wash, attack, review, report), with pause, next, replay and skip; then free exploration (orbit, click a print to read it, choose who to erase, resolve review items, verify the hash chain). seed: none (launcher unavailable)
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.

## Hard requirements
- Everything shown (prints, text, threads, counts, probe results, statuses, hashes) comes from the running backend. No scripted numbers, no fake success. A failed or slow call is shown as such, with a way to retry. needs_review is shown honestly and resolved by the viewer's own click.
- Cinematic: authored camera moves, staging, light, depth, sound optional and off by default, captions that explain each moment to someone who has never heard of the product. Looks good recorded as a video under 5 minutes.
- Works offline after install: no CDN, fonts and libraries self-hosted or bundled. Pick fonts with a reason (not Inter, Space Grotesk, IBM Plex, Fraunces, Playfair).
- `make serve` (or `make web`) builds and serves it from the existing FastAPI app on localhost and prints a URL that works. The API token is never baked into the bundle, logged by the server, or sent in a query string.
- No-WebGL and reduced-motion fallbacks give the same story and controls. Keyboard usable, visible focus, readable contrast over the 3D scene, 390px phone and 1440px and 1920px laptop.
- Stored text is rendered as text, never as HTML.
- Backend changes are only additive (read endpoints, static serving, demo seeding), authenticated, tested; all existing tests still pass.

## Rubric (1000)
Cinematic craft and 3D world 250 | Tells the product story to a first-time viewer 200 | Truthfulness: real data, honest states 150 | Interaction and usability (controls, explore, errors, keyboard, mobile) 150 | Technical quality (frame rate, load size, code, tests, build) 150 | Original identity, no generic AI look 100
