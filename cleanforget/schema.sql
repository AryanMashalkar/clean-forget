CREATE TABLE IF NOT EXISTS subjects (
  id          text PRIMARY KEY,
  wrapped_key bytea,                      -- NULL once shredded
  status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'erasing', 'erased')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  erased_at   timestamptz
);
CREATE TABLE IF NOT EXISTS identifiers (
  subject_id text NOT NULL REFERENCES subjects(id),
  kind       text NOT NULL,
  ciphertext bytea NOT NULL               -- AES-GCM under the subject's key
);
-- Keyed hashes of erased identifiers, so that they cannot be written back later.
CREATE TABLE IF NOT EXISTS suppression (mac bytea PRIMARY KEY);
CREATE TABLE IF NOT EXISTS datapacks (
  id   text PRIMARY KEY,
  role text NOT NULL CHECK (role IN ('customer', 'brand'))
);
CREATE TABLE IF NOT EXISTS items (
  meko_id      text NOT NULL,
  datapack_id  text NOT NULL REFERENCES datapacks(id),
  kind         text NOT NULL,             -- memory | promoted | conversation | knowledge | artifact
  agent_id     text NOT NULL,
  is_lesson    boolean NOT NULL DEFAULT false,
  content_hash text,                      -- artifacts only
  deleted_at   timestamptz,
  PRIMARY KEY (datapack_id, meko_id)
);
CREATE TABLE IF NOT EXISTS item_subjects (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  subject_id  text NOT NULL REFERENCES subjects(id),
  PRIMARY KEY (datapack_id, meko_id, subject_id),
  FOREIGN KEY (datapack_id, meko_id) REFERENCES items
);
CREATE TABLE IF NOT EXISTS item_parents (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  parent_id   text NOT NULL,
  PRIMARY KEY (datapack_id, meko_id, parent_id)
);
CREATE TABLE IF NOT EXISTS reports (
  seq        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  subject_id text NOT NULL REFERENCES subjects(id),
  body       text NOT NULL,               -- canonical JSON, the bytes that are hashed
  prev_hash  text NOT NULL,
  hash       text NOT NULL
);
-- item_subjects holds what an item itself is about; what it inherits is found by walking item_parents.
-- A bare word of someone's name was written: not proof it is about them, so it is reviewed, not deleted.
CREATE TABLE IF NOT EXISTS weak_mentions (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  subject_id  text NOT NULL REFERENCES subjects(id),
  PRIMARY KEY (datapack_id, meko_id, subject_id)
);
-- What an unfinished erasure has found, saved before anything is deleted. Holds no personal data.
CREATE TABLE IF NOT EXISTS journal (
  subject_id text PRIMARY KEY REFERENCES subjects(id),
  state      jsonb NOT NULL
);
-- What the gateway handed to which agent. Meko's call log names only the memories a search returned.
CREATE TABLE IF NOT EXISTS reads (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  agent_id    text NOT NULL,
  at          timestamptz NOT NULL DEFAULT now()
);
-- Written with no subject, no parent and no "about no one": no report can be complete while one stands.
CREATE TABLE IF NOT EXISTS unattributed (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  PRIMARY KEY (datapack_id, meko_id)
);
-- A lesson a person approved (kept in Meko); campaign drafts use only these.
ALTER TABLE items ADD COLUMN IF NOT EXISTS approved boolean NOT NULL DEFAULT false;
-- Keyed hashes of single words of erased names. A write holding one is let through and listed for review.
CREATE TABLE IF NOT EXISTS erased_words (mac bytea PRIMARY KEY);
CREATE TABLE IF NOT EXISTS flags (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  PRIMARY KEY (datapack_id, meko_id)
);
-- A person who was erased and came back of their own accord. Holds no personal data.
CREATE TABLE IF NOT EXISTS consents (
  subject_id text PRIMARY KEY REFERENCES subjects(id),
  at         timestamptz NOT NULL DEFAULT now()
);
-- One data key per artifact (Meko cannot delete artifacts). Destroyed, set to NULL, when anyone in the
-- artifact's lineage at erasure time is erased. Only that makes it "shredded".
CREATE TABLE IF NOT EXISTS artifact_keys (
  datapack_id text NOT NULL,
  meko_id     text NOT NULL,
  wrapped_key bytea,
  PRIMARY KEY (datapack_id, meko_id)
);
-- A reviewed report is appended, not rewritten.
ALTER TABLE reports DROP CONSTRAINT IF EXISTS reports_subject_id_key;
