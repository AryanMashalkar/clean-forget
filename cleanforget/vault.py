"""Subjects and their keys: tokenisation, encryption and crypto-shredding."""

import hashlib
import hmac
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import pii
from .db import DB

_REGISTER_LOCK = 0x636C6563


class Shredded(Exception):
    """The key is destroyed: this data cannot be read any more."""


class Suppressed(Exception):
    """The identifier belongs to an erased person."""


def _seal(key: bytes, data: bytes, aad: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, aad.encode())


def _open(key: bytes, blob: bytes, aad: str) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad.encode())


def _key_file(path, size=32) -> bytes:
    """Read a local key, creating it once (0600) on first use."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_bytes()
    with os.fdopen(fd, "wb") as handle:
        key = secrets.token_bytes(size)
        handle.write(key)
    return key


class Vault:
    def __init__(self, db: DB, secrets_dir, suppression: bool = True):
        self.db, self.suppression = db, suppression
        self._master = _key_file(secrets_dir / "master.key")
        self._mac_key = _key_file(secrets_dir / "suppression.key")

    def _mac(self, kind: str, value: str) -> bytes:
        if kind == "phone":
            canonical = pii.phone_digits(value)
        elif kind == "email" and "@" in value:  # "a.b@x.com" and "ab@x.com" are two mailboxes
            canonical = pii.normalize(value).strip().casefold()
        elif kind == "address":
            canonical = pii.short_forms(value)
        else:
            canonical = pii.compact(pii.unaccent(value))
        return hmac.new(self._mac_key, canonical.encode(), hashlib.sha256).digest()

    def fingerprint(self, words: tuple[str, ...]) -> str:
        """Keyed hash of a run of words, so the erasure journal holds no wording."""
        return hmac.new(self._mac_key, " ".join(words).encode(), hashlib.sha256).hexdigest()

    def _suppressed(self) -> set[bytes]:
        return {bytes(r["mac"]) for r in self.db.all("SELECT mac FROM suppression")}

    # -- subjects ------------------------------------------------------------------------------

    def register(self, identifiers: list[tuple[str, str]], fresh_consent: bool = False) -> str:
        """fresh_consent: the person has agreed anew, so their erased identifiers may be written again."""
        if not identifiers or any(k not in pii.KINDS or not pii.valid(k, v) for k, v in identifiers):
            raise ValueError(
                "identifiers need a known kind and a usable value: a name with a word of two letters, "
                "a phone of 8+ digits, a real email, an address with a house number, or an id of 6+ characters with a digit"
            )
        # One registration at a time, so that the duplicate check and the insert cannot interleave.
        with self.db.lock(), self.db.connect() as guard:
            guard.execute("SELECT pg_advisory_xact_lock(%s)", (_REGISTER_LOCK,))
            return self._register(identifiers, fresh_consent)

    def _name_macs(self, name: str) -> list[bytes]:
        """A full name, either way round. One word on its own is not suppressed: it is shared by too many."""
        words = pii.words(name)
        if len(words) < 2:
            return []
        return [self._mac("name", " ".join(words)), self._mac("name", " ".join(words[::-1]))]

    def _register(self, identifiers, fresh_consent) -> str:
        banned = set() if fresh_consent else self._suppressed()
        unique = [(k, v) for k, v in identifiers if k in ("phone", "email", "id")]
        if any(self._mac(k, v) in banned for k, v in unique):
            raise Suppressed("an identifier belongs to an erased person")
        for _, kind, value in self.live():
            if (kind, self._mac(kind, value)) in {(k, self._mac(k, v)) for k, v in unique}:
                raise ValueError("a subject with that identifier already exists")
        subject, key = "s_" + secrets.token_hex(6), AESGCM.generate_key(256)
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO subjects (id, wrapped_key) VALUES (%s, %s)", (subject, _seal(self._master, key, subject))
            )
            if fresh_consent:
                for kind, value in identifiers:
                    lifted = self._name_macs(value) if kind == "name" else [self._mac(kind, value)]
                    conn.execute("DELETE FROM suppression WHERE mac = ANY(%s)", (lifted,))
                    if kind == "name":
                        words = [self._mac("name", p) for p in pii.name_parts(value)]
                        conn.execute("DELETE FROM erased_words WHERE mac = ANY(%s)", (words,))
                conn.execute("INSERT INTO consents (subject_id) VALUES (%s)", (subject,))
            for kind, value in identifiers:
                conn.execute(
                    "INSERT INTO identifiers VALUES (%s, %s, %s)", (subject, kind, _seal(key, value.encode(), subject))
                )
        return subject

    def key(self, subject: str) -> bytes:
        row = self.db.one("SELECT wrapped_key FROM subjects WHERE id = %s", (subject,))
        if not row or row["wrapped_key"] is None:
            raise Shredded(subject)
        return _open(self._master, bytes(row["wrapped_key"]), subject)

    def live(self, subject: str | None = None) -> list[tuple[str, str, str]]:
        """(subject, kind, value) for every subject whose key still exists."""
        rows = self.db.all(
            "SELECT i.*, s.wrapped_key FROM identifiers i JOIN subjects s ON s.id = i.subject_id "
            "WHERE s.wrapped_key IS NOT NULL AND (%s::text IS NULL OR s.id = %s)",
            (subject, subject),
        )
        keys: dict[str, bytes] = {}
        out = []
        for row in rows:
            sid = row["subject_id"]
            if sid not in keys:
                keys[sid] = _open(self._master, bytes(row["wrapped_key"]), sid)
            out.append((sid, row["kind"], _open(keys[sid], bytes(row["ciphertext"]), sid).decode()))
        return out

    def find(self, identifier: str) -> list[str]:
        """Live subjects with exactly this identifier."""
        def same(kind, value):  # names word for word: "Annmarie" must not select "Ann Marie"
            if kind == "name":
                return [pii.compact(w) for w in pii.words(identifier)] == [pii.compact(w) for w in pii.words(value)]
            return self._mac(kind, identifier) == self._mac(kind, value)

        return sorted({s for s, k, v in self.live() if pii.compact(identifier) and same(k, v)})

    def shred(self, subject: str, then=None) -> None:
        """Destroy the key and identifiers. then(conn) runs in the same transaction."""
        identifiers = [(k, v) for _, k, v in self.live(subject)]
        macs = [self._mac(k, v) for k, v in identifiers if k != "name"]
        macs += [m for k, v in identifiers if k == "name" for m in self._name_macs(v)]
        macs += [self._mac("email", pii.handle(v)) for k, v in identifiers if k == "email" and pii.handle(v)]
        words = [self._mac("name", p) for k, v in identifiers if k == "name" for p in pii.name_parts(v)]
        with self.db.connect() as conn:
            for mac in macs if self.suppression else []:
                conn.execute("INSERT INTO suppression VALUES (%s) ON CONFLICT DO NOTHING", (mac,))
            for mac in words if self.suppression else []:
                conn.execute("INSERT INTO erased_words VALUES (%s) ON CONFLICT DO NOTHING", (mac,))
            conn.execute("DELETE FROM identifiers WHERE subject_id = %s", (subject,))
            conn.execute(
                "UPDATE subjects SET wrapped_key = NULL, status = 'erased', erased_at = now() WHERE id = %s",
                (subject,),
            )
            if then:
                then(conn)
        # Remove the dead row versions that still hold the wrapped key. The WAL and backups keep
        # copies until they rotate; the erasure report says so.
        with self.db.connect() as conn:
            conn.autocommit = True
            conn.execute("VACUUM subjects, identifiers, artifact_keys")

    def suppress_text(self, text: str) -> str:
        """Replace erased identifiers that someone tries to write or search again."""
        banned = self._suppressed()
        if not banned:
            return text
        spans = []
        for m in pii.EMAIL.finditer(text):
            if self._mac("email", m.group()) in banned:
                spans.append(m.span())
        for m in pii._LONG_NUMBER.finditer(text):
            if self._mac("phone", m.group()) in banned:
                spans.append(m.span())
        tokens = list(pii.re.finditer(f"{pii.WORD}+", text))
        for size in range(12, 0, -1):
            for i in range(len(tokens) - size + 1):
                start, end = tokens[i].start(), tokens[i + size - 1].end()
                run, before, after = text[start:end], text[:start], text[end:]
                if pii.re.search(r"\d[\-/]$", before) or (run[-1].isdigit() and pii.re.match(r"[\-/.]\d", after)):
                    continue  # a piece of a longer flat number or id
                if self._mac("name", run) in banned:
                    if not (run.replace(" ", "").isalpha() and pii.extended(text, start, end)):
                        spans.append((start, end))
                elif self._mac("address", run) in banned:
                    spans.append((start, end))
        out, last = [], 0
        for start, end in sorted(spans, key=lambda s: (s[0], -s[1])):
            if start >= last:
                out += [text[last:start], "[erased]"]
                last = end
        return "".join(out) + text[last:]

    def holds_erased_word(self, text: str) -> bool:
        """Whether text holds one word of an erased person's name (which may well be someone else)."""
        banned = {bytes(r["mac"]) for r in self.db.all("SELECT mac FROM erased_words")}
        return any(self._mac("name", w) in banned for w in pii.words(pii.TOKEN.sub(" ", text))) if banned else False

    # -- artifacts ------------------------------------------------------------------------------

    def seal_artifact(self, datapack: str, data: bytes) -> tuple[bytes, bytes]:
        """(ciphertext, wrapped key): every artifact gets its own data key."""
        key = AESGCM.generate_key(256)
        return _seal(key, data, datapack), _seal(self._master, key, "artifact:" + datapack)

    def open_artifact(self, datapack: str, artifact: str, blob: bytes) -> bytes:
        row = self.db.one(
            "SELECT wrapped_key FROM artifact_keys WHERE datapack_id = %s AND meko_id = %s", (datapack, artifact)
        )
        if not row or row["wrapped_key"] is None:
            raise Shredded("this artifact's key is gone")
        try:
            key = _open(self._master, bytes(row["wrapped_key"]), "artifact:" + datapack)
            return _open(key, blob, datapack)
        except InvalidTag:
            raise Shredded("wrong key") from None

    def destroy_artifact_keys(self, datapack: str, artifacts) -> None:
        self.db.run(
            "UPDATE artifact_keys SET wrapped_key = NULL WHERE datapack_id = %s AND meko_id = ANY(%s)",
            (datapack, list(artifacts)),
        )

    def artifact_shredded(self, datapack: str, artifact: str) -> bool:
        """True only if we sealed it and its key is destroyed."""
        row = self.db.one(
            "SELECT wrapped_key IS NULL AS gone FROM artifact_keys WHERE datapack_id = %s AND meko_id = %s",
            (datapack, artifact),
        )
        return bool(row and row["gone"])
