# Clean Forget

A marketing team of agents shares customer memory in [Meko](https://github.com/yugabyte/meko). When a
customer asks to be erased (India DPDP / GDPR), Clean Forget finds what is linked to them, deletes
or crypto-shreds it, keeps the lesson that is not about them, attacks itself to get the person back, and
writes a hash-chained erasure report. It has an HTTP API and a [web app](#web-app) that shows it happening.
It is an engineering control, not legal advice or a
certification of compliance.

## What you get (30 seconds)

`make demo`, on synthetic customers (ids shortened; they differ each run):

```
Customer asks to be erased...
  memory       00942ff7  deleted                found by lineage+token
  promoted     94efbb85  kept (lesson)          found by lineage
  conversation f833433f  deleted                found by lineage
  conversation b20fb4ab  deleted                found by lineage+token
  knowledge    b269b68c  deleted                found by lineage+token
  artifact     f60f0879  shredded (encrypted)   found by lineage+token
  lesson 94efbb85: kept (3 other contributors, k=3)
  seen by copy          00942ff7 memory
  seen by copy          f60f0879 artifact
  seen by copy          f833433f conversation
  seen by segmentation  00942ff7 memory
Attack: 72 probes, 0 recoveries, 0 suspected copies
  review 94efbb85 (promoted): reads much like erased text (similarity 0.555)
Status: needs_review in 2.2s.

Reviewer step (a person's job, scripted here; POST /erasures/{subject}/review):
  94efbb85 reads: "Campaign learning: customers in this segment respond to morning, discount, email."
  decision: keep, a campaign generality about no one person
Status after review: complete.
```

The review is real: the semantic sweep errs toward it, and the demo's generic campaign lesson lands just over
its 0.55 threshold. A person reads it and keeps or deletes it; a new report saying which is added to the
chain and the first one stays.

```mermaid
flowchart LR
  A[research / segmentation / copy agents] --> G[Gateway: tokens only]
  G --> M[(Meko: memory, knowledge, conversations and decision traces,<br/>promoted memory, artifacts, learnings, call log)]
  G --> P[(PostgreSQL: encrypted token map, lineage, reads, report chain)]
  E[Eraser] --> P
  E --> M
  E --> X[Attacker: searches, export, Context Gaps]
  X --> M
```

### Who saw this person

Every report has an `exposure` list: which agent was handed which of the person's items, from Meko's own
call log (the ids each memory search returned) and the gateway's read log (searches, reads by id, traces,
artifacts). The copy agent works from the segmentation agent's decision trace in Meko, so both show up.

### A report (cut to two entries per list)

```json
{"status": "complete",
 "found": [{"store": "memory", "found_by": ["lineage", "token"], "action": "deleted"},
           {"store": "promoted", "found_by": ["lineage"], "action": "kept (lesson)"}],
 "exposure": [{"agent": "copy", "item": "f6ab80a1-…", "store": "memory", "via": ["gateway"],
               "first_seen": "2026-12-25T13:20:57", "last_seen": "2026-12-25T13:20:57"}],
 "lessons": [{"other_contributors": 3, "k": 3, "action": "kept"}],
 "not_deletable": [{"what": "artifact: this Meko build has no artifact_delete",
                    "remedy": "none needed, ciphertext", "harmless": true}],
 "needs_review": [],
 "memory_extractor": {"enabled": false, "queued_turns": 0},
 "attack": {"probes": 51, "recovered": [], "weak": [], "suspected_copies": []},
 "hash": "e34495bf…", "prev_hash": "00000000…"}
```

## Web app

```sh
make web      # needs Node 22.13+; builds web/ and serves it with the API on 127.0.0.1:8099
```

Open the address it prints. A directed story (about two minutes) registers synthetic customers, has the
agents write, takes one erasure request and shows what was found, washed out, attacked, left for a person
and sealed; then you can look around, read any record as stored and as a reader gets it, erase another
customer and check the report chain. It works without WebGL and with reduced motion.

- After an erasure, **Try to get them back** (in Explore) takes anything you type, runs it through
  `context_search`, `memory_search` and `knowledgebase_search` and against every stored record, and shows what
  came back. The words go to Meko only in searches it does not record, and the app neither stores, logs nor
  echoes them; if Meko has been set to keep call contents, or is not on this computer, the box
  refuses. It matches wording, so it does not
  show that no paraphrase is left.
- It runs on its own new database schema, and "new room" deletes that schema's datapacks only.
- The address carries a one-time pairing code in its fragment, traded once for the API token, which is kept
  in the tab's session storage. A second browser asks for the token.
- It adds `POST /demo/pair`, `POST /demo/reset`, `GET /demo/hall` (what Meko holds, with what a reader can
  make of it), `POST /demo/probe` (the attacker's searches, counted) and `POST /demo/try` (your own words). All but `pair` need the token.
  `make serve` does not have these routes.
- Design notes: [DESIGN.md](DESIGN.md). Frontend tests: `cd web && npm test`.

## Hosting

[DEPLOY.md](DEPLOY.md): Dockerfiles and compose for a small VM, with a public mode that rate-limits and stores
only the story's own made-up notes. **Untested: the images have never been built.**

## Why a normal delete is not enough

In the benchmark ([RESULTS.md](RESULTS.md)), searching for a customer by name and deleting the matches
(including promoted memories over REST) left 12 of 36 planted items readable: derived notes without the
name, and artifacts. Clean Forget left 0 of 36. Those items were written with their subject or parents
named. **Without that, detection is much weaker.** In 23 hard cases about an erased person, when the writer
names nothing, 5 were removed and the other 18 kept the report from saying `complete` (none missed). When
the writer wrongly declares the item to be about no one, **9 were missed** while the report said
`complete` (nickname, misspelling, initials, handle, pronoun, transliteration and the like). In the local
Meko build, we also found:

| Left behind by ordinary deletes | What Clean Forget does |
| --- | --- |
| Promoted memories: no MCP tool deletes them | REST `DELETE /api/v1/promoted-memories/:id` |
| Artifacts: there is no delete at all | Each is stored encrypted under its own key in PostgreSQL; the key is destroyed when anyone in its lineage is erased |
| `memory_history` keeps old values of deleted memories | Identifiers the gateway recognises are sent only as tokens, so history holds tokens |
| Context Gaps keep the text of poor searches | Queries are tokenised; matching rows are deleted; the attack's own searches are not recorded |

## Setup

Needs Linux, Python 3.13, PostgreSQL 16 server binaries, and either a local Meko or what it takes to
build one (git, Go 1.26+, Node 22.13+, npm, a C compiler).

```sh
make setup    # virtualenv; find or build Meko and start it; create a private PostgreSQL cluster
make demo     # campaign, erasure request, attack, report (synthetic people)
make test     # tests against the real Meko and PostgreSQL
make bench    # naive delete vs Clean Forget; rewrites RESULTS.md
make serve    # HTTP API on 127.0.0.1:8099
make stop     # stop the Meko and PostgreSQL that setup started
```

`make setup` uses a Meko that already answers on `MEKO_URL`, else `MEKO_BIN` or `meko` on PATH, else it
builds the pinned revision of [yugabyte/meko](https://github.com/yugabyte/meko) into `.local/` and runs it
there in the foreground mode (no login service; its models download on first start). Verified from a fresh
clone with an empty HOME on the development machine (Linux, as root, behind a proxy). Meko's official
installer (`curl -fsSL https://mekodata.ai/install.sh | sh`) should work too, with `MEKO_TOKEN_FILE` set to
`~/.meko/client.token`; **not tried**, as that host was unreachable there. `.github/workflows/ci.yml` runs
the tests, demo and benchmark; **it has not run yet** (this repository is not published).

| Variable | Default |
| --- | --- |
| `MEKO_URL`, `MEKO_TOKEN_FILE` | `http://127.0.0.1:7777`, `.local/mekohome/.meko/client.token` |
| `MEKO_BIN`, `MEKO_HOME`, `MEKO_SRC`, `MEKO_REF` | used by `scripts/meko.sh` |
| `CF_DATABASE_URL`, `CF_TEST_DATABASE_URL` | unix socket in `CF_PGDIR`, port `CF_PGPORT` (5433) |
| `CF_PGDIR`, `PGBIN` | `.local/pg` (as root: `/var/tmp/cleanforget-pg`); newest `/usr/lib/postgresql/*/bin` |
| `CF_SECRETS_DIR` | `./.secrets` (master key, suppression key, API token; git-ignored) |
| `CF_K_THRESHOLD` | `3`: contributors a lesson needs besides the erased person |
| `CF_SUPPRESSION` | `on`: keep keyed hashes of erased identifiers |
| `CF_LLM_URL`, `CF_LLM_API_KEY`, `CF_LLM_MODEL` | unset: a deterministic offline model |
| `MEKO_MCP_URL`, `MEKO_API_URL`, `MEKO_TOKEN` | derived from `MEKO_URL` and the token file; set these for a Meko elsewhere (https only) |
| `CF_PLAYBOOK` | `cf-erasure-playbook`: the Meko datapack for what erasures learn; `off` |

With a model configured (any OpenAI-compatible chat URL), it chooses what segmentation selects and writes
the draft and the lesson; it sees tokens only, and what it writes is redacted again. Tested against a local
stand-in server, **not against a real model**.

## Meko Cloud and a real model

Set the variables above (see [.env.example](.env.example); keys stay out of the repository) and run
`make cloud-check`. It tries each thing Clean Forget needs on a throwaway datapack of made-up text and says
what worked. It passes against the local Meko. **It has not been run against Meko Cloud or a real model.**
**The eraser does not run on Meko Cloud.** By Meko's own source (`src/meko/docs/api.md` at the pinned
revision), these things used here are the local build's and not Meko Cloud's:

| Local build only | What depends on it | On Meko Cloud |
| --- | --- | --- |
| Datapack export (`GET /datapacks/{id}/export`) | The eraser reads every record through it, before and after deleting; also the call log, the hall in the web app, `/items/{id}/why`'s readers | Erasure stops at its first read; nothing is deleted |
| Context Gaps (`/datapacks/{id}/questions`) | Removing recorded search text about the person | Not available |
| Memory extractor setting | A line in every report | Not available |
| `knowledgebase_upload_file` (by path) | Every knowledge note the gateway writes | Writing knowledge fails |
| Search `filters` | Reading erasure learnings | Learnings are not read |
| Call-contents setting, `X-Meko-Client` | "Try to get them back" | The box refuses |

There is no fallback. One built on listing each store over REST and a ledger of ids would not see records
written around the gateway, and could not be checked here without a Cloud account, so it is not offered.

## Meko's self-learning

- **Learnings** (Meko's review queue): `GET /learnings`, and `POST /memories/{id}/keep` is a person
  approving one. Besides the notes selected now, campaign drafts quote up to three a person has kept. A lesson the eraser
  rewrote from other people's notes waits in the queue again unless it was promoted.
- **Memory extraction**: whatever Meko's extractor derives from a turn carries that turn's id
  (`meko_message_id`), and goes when the turn's conversation goes. **The extractor itself has not run here:**
  it needs a signed-in Claude Code. The tracing is tested with memories written in the shape Meko's source
  gives extracted ones, and `test_extractor_end_to_end` is skipped unless you have run
  `meko memory-extractor use claude`. The report records whether it was on. It would send turns (tokens,
  not identifiers, for registered people) to the model provider.

### The eraser's self-learning loop

After each erasure the eraser writes a memory in Meko (datapack `cf-erasure-playbook`, `CF_PLAYBOOK` to rename,
`off` to disable): which kinds of store held the person's data, how each was found (lineage, token,
identifier, source turn), how records had been derived from each other, and which stores held data with no
recorded link. When a person deletes a record at review, that is written too. The next erasure retrieves these
with a filtered `memory_search` before it looks, and in the stores they name it lowers its wording sweep's bar
(cosine 0.55 to 0.45; shared words 60% to 40%). The report's `learned` says what was retrieved, where it looked
wider and how many records were flagged only because of that.

The effect is narrow, and is this: in `tests/test_learning.py` an unlinked note sharing half the words of the
erased person's note is missed by a first erasure, and sent to a person by one that follows a confirmed miss.
It never deletes anything by itself, it does not widen what is read (every record already is), it will also
flag more false alarms, and it has not been measured on real data. Learnings are assembled from a fixed list of
words only, never from record text, identifiers or ids (tested).

### Why is this item here?

`GET /items/{id}/why`, and "Why" on a print in the web app, put together for one item: the agent that wrote
it, who was handed it (the gateway's read log, and the ids Meko's call log lists for memory searches), what it
was made from and what was made from it, the reasoning, plan and produced memories of the conversation turns
behind it or choosing it (Meko's REST conversation trace), and what each erasure report says about why it was deleted,
shredded, kept or sent to a person. It shows stored text, so names stay tokens. Meko's call log holds no
arguments (call contents are off by default), and a deleted conversation's trace goes with it.

## How it works

```
agents ──> Gateway ──(tokens only)──> Meko: memory, conversations + decision traces,
             │                              knowledge base, promoted memory, artifacts
             ├──> PostgreSQL: encrypted token map, lineage graph, report chain
Eraser ──────┘──> Attacker ──> searches, export, Context Gaps
```

1. **Gateway.** Names, phones, emails, addresses and ids of registered people become tokens such as
   `[s_1a2c9814ab25:phone]`, also with accents, a digit typed for a letter, a plural, `Rd` for `Road`, or an
   an email spelled out with "dot" and "at". A mailbox name written alone ("room.101" also reads as "room 101")
   becomes their token only when they are named in `subjects`; anywhere else it is hidden as `[id]`, and on
   erasure goes to review rather than being deleted.
   An address (which needs a house number) or an id (six characters with a digit) becomes a token only for a
   declared person, or the only one named; in anyone else's note it is hidden as `[address]` or `[id]` and
   noted for review. A single word of the name of someone not named in `subjects` becomes
   `[name]`, and so is a full name that is part of a longer one ("Ravi Kumar Sharma") or sits in a note
   declared about another customer. Text that still looks personal is refused without quoting it, as is anything shaped like a token
   that was never issued. Only five agent names are accepted.
2. **Attribution fails closed.** A write names its `subjects`, its `parents`, or says `about_no_one`. One
   that does none, and in which no registered person is recognised, is accepted but listed (`GET /review`),
   and **no report is `complete` while it stands** (`POST /items/{id}/attribute` settles it).
3. **Lineage.** Subjects are inherited through any number of generations, across datapacks.
4. **Erasure.** Items tied to the person by lineage, token, the turn Meko extracted them from, or a phone,
   whole email address or full name (whole words) are deleted, over a full export of each datapack; artifacts lose their
   key and count as shredded only then. **An address or id alone deletes nothing**: households and numbers
   are shared, so such a record goes to review. A single name word never deletes anything either. A full
   name alone does not delete a record when it is part of a longer name, is written as one plain word
   ("Annmarie" for "Ann Marie"), the record is another customer's, or another customer's name is the same
   or holds it: all of these go to review. Writes wait
   while an erasure runs. What was found is journalled (ids and keyed hashes, no wording) before anything is
   deleted.
5. **Sweep.** Before deleting, Meko's memory and knowledge are searched (unrecorded) with the wording of the
   person's own items, and conversations and artifacts, which those searches do not reach, are compared word
   for word (60% of the content words). Anything close that isn't recorded as someone else's, and any such
   lesson, goes to review.
6. **Lessons.** Kept word for word only if never tagged or tokenised as theirs, holding none of their data
   and with `k` other contributors. Otherwise, with `k` contributors, derived again from the other people's
   source notes, never from the old wording; else deleted.
7. **Attack.** Searches by every identifier, reads every record, export file and Context Gap, and looks for
   six-word runs copied from erased items.
8. **Report.** `incomplete` if something identifying remains or cannot be deleted. `needs_review` for a
   possible copy or paraphrase, one word of their name, an undeclared write, a record lineage cannot account
   for, or a missing datapack. Otherwise `complete`, which means no more than the limitations in the report
   say. `POST /erasures/{subject_id}/review` with `item_id` and `decision` (`keep` or `delete`) settles a
   reviewed item; deleting one also shreds the artifacts made from it and lists its other children. Chained by SHA-256, stored in PostgreSQL and as a Meko artifact with no personal data. Publish the
   chain head elsewhere if it must resist a database admin.
9. **Afterwards.** Their full name, phone, email, mailbox name, address (also with `Rd` for `Road` and the
   like) and ids cannot be written back (`[erased]`). One word of the name is left alone (it is shared by too many people) and the item is listed
   in `GET /review`. If they come back, `POST /subjects` with `fresh_consent: true` lifts the block and
   records that it did.

Meko features used: separate customer and brand datapacks, memory, knowledge base, conversations with
`reasoning` and `plan` (written, and read back by the next agent), `memory_promote`, learnings and
keep-as-memory, artifacts, `context_search` (its `token_savings` is returned by `/search`), the call log,
Context Gaps, `datapack_metrics` (`/metrics`), datapack export.

## API

`make serve`, then send `Authorization: Bearer <token>` (hex of `.secrets/api.token`). Interactive
docs are at `/docs`.

```sh
T=$(od -An -tx1 .secrets/api.token | tr -d ' \n')
api() { curl -s --noproxy '*' -H "Authorization: Bearer $T" -H 'Content-Type: application/json' "$@"; }
api -d '{"name":"Asha Verma","phone":"9812345678"}' http://127.0.0.1:8099/subjects
api -d '{"text":"Asha Verma prefers mornings","subjects":["<subject_id>"]}' http://127.0.0.1:8099/memories
api -d '{"identifier":"9812345678"}' http://127.0.0.1:8099/erasures
```

| Route | Purpose |
| --- | --- |
| `POST /subjects` | Register identifiers (name, phone of 8+ digits, email, address with a house number, id of 6+ with a digit; `fresh_consent`); returns `subject_id` |
| `POST /memories`, `/memories/{id}/promote`, `/memories/{id}/keep` | Remember (`subjects`, `parents`, `about_no_one`, `lesson`), promote, approve |
| `GET /items/{id}/why` | Decision trace of one item: writer, readers, lineage, the turns' reasoning and plan from Meko, why an erasure deleted or kept it |
| `GET /review`, `POST /items/{id}/attribute`, `GET /learnings` | What a person should look at |
| `POST /conversations`, `/knowledge`, `/artifacts`; `GET /artifacts/{id}` | Other stores |
| `POST /search` | Redacted `context_search`; hit ids can be used as `parents` |
| `POST /campaigns` | Run segmentation and copy agents |
| `POST /erasures` | By `subject_id` or exact `identifier` |
| `POST /erasures/{subject_id}/review` | A person keeps or deletes an item the report sent to review |
| `GET /erasures/{subject_id}`, `/reports/verify`, `/subjects/{id}/items`, `/metrics`, `/health` | Reports and state |
| `DELETE /datapacks/{id}` | Drop a whole datapack and its lineage: the remedy when something cannot be deleted |

## What the detector cannot catch

It matches patterns; it does not understand text. From the benchmark, these are not noticed: a misspelt
name, initials, a nickname, a user handle (other than the email's mailbox name), a pronoun, an indirect description,
a paraphrase (the sweep catches some), a phone number
split across a sentence, a name transliterated into another script, and a name with a case ending attached
(Marathi, Tamil and other languages that do this). Also names of **unregistered** people with no "Mr." or
"my name is". Such text is erased only if it was written with its subject or parents named.
**Pass `subjects` and `parents`, and do not say `about_no_one` unless it is true.** The hard cases were written by the detector's author, so real text will
likely do worse.

## Limits

- Not covered: backups, PostgreSQL WAL (it holds the wrapped key until recycled), filesystem free space,
  SQLite free pages in Meko, LLM provider logs. Restoring an old backup restores the person.
- Data written to Meko around the gateway is deleted where possible, but Meko's memory history and
  artifacts keep it. The report says `incomplete`; the remedy is `DELETE /datapacks/{id}`, which drops
  everything in that datapack.
- A record written around the gateway, and every undeclared write, makes each later erasure `needs_review`
  until it is removed or attributed. In a busy team that is a real queue to work through.
- The sweep's thresholds (0.55 cosine; 60% shared words) were chosen on a handful of examples; expect both
  false alarms and misses. For conversations and artifacts it is word overlap only, so a paraphrase in other
  words passes. An erasure takes about 6 seconds in the benchmark.
- An unregistered person with exactly the same full name cannot be told apart: a record naming them that
  nobody declared about another customer is deleted. A longer name is noticed only by its capital letters
  ("ravi kumar sharma" in lower case counts as "Ravi Kumar"), and a capitalised word beside a name ("Then
  Ravi Kumar rang") sends an undeclared record to review instead of deleting it.
- The write block errs the other way: after "Ann Marie" is erased, "Annmarie" is written as `[erased]`, and
  while "Ann Marie" is registered a note saying "Annmarie" is refused.
- A phone number followed or preceded by more digits after a space is still read as that phone.
- A record holding a shared address or id keeps the erased person's report at `needs_review` until a person
  settles it, and keeping it means that value stays readable there.
- The reviewer is not identified: whoever holds the API token can keep or delete a reviewed item.
- A memory marked as extracted by someone holding the Meko token is believed, and adopted into lineage.
- The exposure list holds only reads through the gateway and Meko's memory searches (90 days).
- After erasure, a single word of their name can be written again; it is listed, not hidden.
- The suppression list is pseudonymous data. With its key, phone numbers can be brute-forced, and
  `POST /subjects` tells an API user that a phone or email was erased. `CF_SUPPRESSION=off` avoids both,
  and then erased identifiers can be written again.
- An item about two people goes when either is erased, and so does a multi-person artifact. Artifacts written
  before per-artifact keys (an earlier version's database) cannot be opened or called shredded.
- While a person is registered, words of their name are hidden even where they are ordinary words ("rose").
  Words of a single letter are never matched; two-letter ones are.
- A lesson that holds something about one person but no name, token or copied wording, and was never
  tagged with them, is kept if `k` others contributed to it (the sweep lists it only if it reads much like their notes).
- Only datapacks created through this app are searched. One API token, no per-agent permissions; do not
  expose the API or give agents the Meko token or database directly.
- Built for a demo's scale: each write decrypts every identifier, each erasure exports every datapack.
- Verified against the local open-source Meko only. Meko Cloud may differ, in particular in how Context
  Gaps treats the header the attack uses to stay unrecorded (the attack checks for this and reports it).

## License

MIT
