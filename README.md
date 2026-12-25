# Clean Forget

A marketing team of agents shares customer memory in [Meko](https://github.com/yugabyte/meko). When a
customer asks to be erased (India DPDP / GDPR), Clean Forget finds what is linked to them, deletes
or crypto-shreds it, keeps the lesson that is not about them, attacks itself to get the person back, and
writes a hash-chained erasure report. Backend only. It is an engineering control, not legal advice or a
certification of compliance.

## Why a normal delete is not enough

In the benchmark ([RESULTS.md](RESULTS.md)), searching for a customer by name and deleting the matches
(including promoted memories over REST) left 12 of 36 planted items readable: derived notes without the
name, and artifacts. Clean Forget left 0 of 36. Those items were written with their subject or parents
named. **Without that, it does much worse:** of 23 hard cases about an erased person, 5 were removed, 8
were kept and reported for review, and 10 were missed while the report said `complete` (nickname,
misspelling, paraphrase, pronoun, transliteration and the like). In the local Meko build, we also found:

| Left behind by ordinary deletes | What Clean Forget does |
| --- | --- |
| Promoted memories: no MCP tool deletes them | REST `DELETE /api/v1/promoted-memories/:id` |
| Artifacts: there is no delete at all | Those tied to a person are stored encrypted under their key, which is then destroyed |
| `memory_history` keeps old values of deleted memories | Identifiers the gateway recognises are sent only as tokens, so history holds tokens |
| Context Gaps keep the text of poor searches | Queries are tokenised; matching rows are deleted; the attack's own searches are not recorded |

## Setup

Needs: Linux, Python 3.13, PostgreSQL 16 binaries, and a built local Meko (not included).
Defaults match the development machine; override with the variables below.

```sh
make setup    # virtualenv, start Meko if it is down, create and start a private PostgreSQL cluster
make demo     # campaign, erasure request, attack, report (synthetic people)
make test     # tests against the real Meko and PostgreSQL
make bench    # naive delete vs Clean Forget; rewrites RESULTS.md
make serve    # HTTP API on 127.0.0.1:8099
```

| Variable | Default |
| --- | --- |
| `MEKO_URL`, `MEKO_TOKEN_FILE` | `http://127.0.0.1:7777`, `/home/user/mekohome/.meko/client.token` |
| `MEKO_BIN`, `MEKO_HOME` (to start Meko) | `/home/user/yugabyte/meko/src/meko/bin/meko`, `/home/user/mekohome` |
| `CF_DATABASE_URL`, `CF_TEST_DATABASE_URL` | socket in `/home/user/pgdata`, port 5433 |
| `CF_PGDIR`, `CF_PGPORT`, `PGBIN` | used by `scripts/postgres.sh` |
| `CF_SECRETS_DIR` | `./.secrets` (master key, suppression key, API token; git-ignored) |
| `CF_K_THRESHOLD` | `3`: contributors a lesson needs besides the erased person |
| `CF_SUPPRESSION` | `on`: keep keyed hashes of erased identifiers |
| `CF_LLM_URL`, `CF_LLM_API_KEY`, `CF_LLM_MODEL` | unset: a deterministic offline model. The HTTP adapter is untested |

## How it works

```
agents ──> Gateway ──(tokens only)──> Meko: memory, conversations + decision traces,
             │                              knowledge base, promoted memory, artifacts
             ├──> PostgreSQL: encrypted token map, lineage graph, report chain
Eraser ──────┘──> Attacker ──> searches, export, Context Gaps
```

1. **Gateway.** Names, phones, emails, addresses and ids of registered people become tokens such as
   `[s_1a2c9814ab25:phone]`. A single word of the name of someone not named in `subjects` becomes
   `[name]` and is noted for review. Text that still looks personal is refused without quoting it, as is
   anything shaped like a token that was never issued. Only five agent names are accepted.
2. **Lineage.** Every item records its subjects and parents. Subjects are inherited through any number
   of generations.
3. **Erasure.** Items tied to the person by lineage, by their token, or by a phone, email, address, id or
   full name (for writes that went around the gateway) are deleted or shredded, over a full export of
   each datapack. A single name word never deletes anything: it may be another person, or the word
   "rose". Writes wait while an erasure runs. What was found is journalled (keyed hashes, no wording)
   before anything is deleted, so a retry after a failure cannot forget it.
4. **Lessons.** Kept word for word only if it was never tagged or tokenised as theirs, holds none of
   their data and has `k` other contributors. Otherwise, with `k` contributors, it is derived again from
   the other people's source notes, never from the old wording; else deleted.
5. **Attack.** Searches by every identifier, reads every record, export file and Context Gap, and looks
   for six-word runs copied from erased items.
6. **Report.** `incomplete` if something identifying remains or cannot be deleted. `needs_review` if there
   is a possible copy, an item holding one word of their name, a record the lineage cannot account for (a
   write around the gateway, or one that failed half way) or a datapack that has gone missing. Otherwise
   `complete`, which means no more than what the last limitation in the report says. Chained by SHA-256,
   stored in PostgreSQL and as a Meko artifact with no personal data (a repeated `POST /erasures` puts
   the artifact back if Meko failed then). Publish the chain head elsewhere if it must resist a database
   admin.

Meko features used: separate customer and brand datapacks, memory, knowledge base, conversations with
`reasoning` and `plan`, `memory_promote`, artifacts, `context_search` (its `token_savings` is returned by
`/search`), `datapack_metrics` (`/metrics`), datapack export.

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
| `POST /subjects` | Register identifiers (name, phone of 8+ digits, email, address, id); returns `subject_id` |
| `POST /memories`, `/memories/{id}/promote` | Remember (`subjects`, `parents`, `lesson`), promote |
| `POST /conversations`, `/knowledge`, `/artifacts`; `GET /artifacts/{id}` | Other stores |
| `POST /search` | Redacted `context_search`; hit ids can be used as `parents` |
| `POST /campaigns` | Run segmentation and copy agents |
| `POST /erasures` | By `subject_id` or exact `identifier` |
| `GET /erasures/{subject_id}`, `/reports/verify`, `/subjects/{id}/items`, `/metrics`, `/health` | Reports and state |
| `DELETE /datapacks/{id}` | Drop a whole datapack and its lineage: the remedy when something cannot be deleted |

## What the detector cannot catch

It matches patterns; it does not understand text. From the benchmark, these are not noticed: a misspelt
name, initials, a nickname, a user handle, a pronoun, an indirect description, a paraphrase, a phone number
split across a sentence, a name transliterated into another script, and a name with a case ending attached
(Marathi, Tamil and other languages that do this). Also names of **unregistered** people with no "Mr." or
"my name is". Such text is erased only if it was written with its subject or parents named.
**Pass `subjects` and `parents`.** The hard cases were written by the detector's author, so real text will
likely do worse.

## Limits

- Not covered: backups, PostgreSQL WAL (it holds the wrapped key until recycled), filesystem free space,
  SQLite free pages in Meko, LLM provider logs. Restoring an old backup restores the person.
- Data written to Meko around the gateway is deleted where possible, but Meko's memory history and
  artifacts keep it. The report says `incomplete`; the remedy is `DELETE /datapacks/{id}`, which drops
  everything in that datapack.
- A record written around the gateway makes every later erasure `needs_review` until it is removed.
- The suppression list is pseudonymous data. With its key, phone numbers can be brute-forced, and
  `POST /subjects` tells an API user that a phone or email was erased. `CF_SUPPRESSION=off` avoids both,
  and then erased identifiers can be written again.
- An item about two people goes when either is erased, and a multi-person artifact becomes unreadable.
- Name words are hidden even where they are ordinary words ("rose"), and stay blocked after erasure.
  Words of a single letter are never matched; two-letter ones are.
- A lesson that holds something about one person but no name, token or copied wording, and was never
  tagged with them, is kept if `k` others contributed to it.
- Only datapacks created through this app are searched. One API token, no per-agent permissions; do not
  expose the API or give agents the Meko token or database directly.
- Built for a demo's scale: each write decrypts every identifier, each erasure exports every datapack.
- Verified against the local open-source Meko only. Meko Cloud may differ, in particular in how Context
  Gaps treats the header the attack uses to stay unrecorded (the attack checks for this and reports it).

## License

MIT
