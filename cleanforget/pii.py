"""Finding identifiers in free text: normalisation, matchers and a fail-closed leak detector.

This is pattern matching, not understanding. See README "What the detector cannot catch".
"""

import functools
import re
import sys
import unicodedata

# Look-alike letters that would let "Рriya" (Cyrillic Er) slip past a Latin match.
_CONFUSABLES = str.maketrans("АВЕКМНОРСТХаеорсухіІ", "ABEKMHOPCTXaeopcyxiI")
KINDS = ("name", "phone", "email", "address", "id")
_TOKEN = rf"\[s_[0-9a-f]{{12}}:(?:{'|'.join(KINDS)})\]"
TOKEN = re.compile(rf"\[(s_[0-9a-f]{{12}}):(?:{'|'.join(KINDS)})\]")
# Anything that is left looking like a token after the issued ones are taken out is a forgery.
TOKEN_LIKE = re.compile(r"\[\s*s_[0-9a-f]", re.I)
_PROTECTED = re.compile(rf"({_TOKEN}|\[name\]|\[address\]|\[id\]|\[erased\])")
# Kinds that others share (a household, a year, an amount): a match alone does not say whose record it is.
SOFT = ("address", "id")
# Python's \w leaves out combining marks, which would shatter Hindi (and most Indic) words.
_MARKS = "".join(c for c in map(chr, range(sys.maxunicode + 1)) if unicodedata.category(c)[0] == "M")
WORD = rf"(?:[^\W_]|[{_MARKS}])"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_OBFUSCATED_EMAIL = re.compile(r"[\w.+-]+\s*[\[(]\s*at\s*[\])]\s*[\w-]+", re.I)
# "meena dot s84 at example dot com" and "a.b (at) x.com". A bare "at" needs spelled-out dots, so that
# "shop at example.com" is left alone.
_DOT = r"(?:\s*[\[(]\s*dot\s*[\])]\s*|\s+dot\s+)"
_TLD = r"(?:com|in|org|net|co|io|edu|gov)\b"
# With a bare "at", not "in" or "co" alone: "look at the dot in the corner".
_SPOKEN_TLD = rf"(?:(?:com|org|net|io|edu|gov)\b|(?:co|ac){_DOT}in\b)"
_SPOKEN_EMAIL = re.compile(
    rf"(?<![\w.@+-])([\w+-]+(?:(?:\.|{_DOT})[\w+-]+)*)(?:"
    rf"\s+at\s+([\w-]+(?:{_DOT}[\w-]+)*?{_DOT}{_SPOKEN_TLD})"
    rf"|\s*[\[(]\s*at\s*[\])]\s*([\w-]+(?:(?:\.|{_DOT})[\w-]+)*(?:\.|{_DOT}){_TLD}))",
    re.I,
)
# "P r i y a" or "P.r.i.y.a": single letters kept apart to dodge matching.
_SPACED = re.compile(r"(?<![^\W_])(?:[^\W\d_][\s.\-_*]+){2,}[^\W\d_](?![^\W_])")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_LONG_NUMBER = re.compile(r"\d(?:[\s\-.()/_*]{0,2}\d){7,}")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_SPELLED = re.compile(r"(?:\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b[\s,\-]*){6,}", re.I)
_INTRODUCTION = re.compile(
    r"\b(?:(?:Mr|Mrs|Ms|Dr|Shri|Smt)\b\.?|(?i:my name is|i am|i'm|this is|customer named))\s+[A-Z][a-z]{2,}"
)


# Spellings that are the same word: accents, a digit or sign typed for a letter, short forms in addresses.
_LOOKALIKE = {"a": "a@4", "e": "e3", "i": "i1", "o": "o0", "s": "s5$", "t": "t7"}
_ACCENTED: dict[str, str] = {}
for _c in map(chr, range(0xC0, 0x250)):
    _base = unicodedata.normalize("NFD", _c)[0].lower()
    if _base.isascii() and _base.isalpha() and _base != _c:
        _ACCENTED[_base] = _ACCENTED.get(_base, "") + _c
_SHORT = [("road", "rd"), ("street", "st"), ("lane", "ln"), ("avenue", "ave"), ("apartment", "apt")]
# Mailbox names that belong to a role, not a person.
_ROLES = {"contact", "marketing", "support", "accounts", "office", "enquiry", "noreply", "billing"}


def unaccent(text: str) -> str:
    """Without Latin accents. Vowel signs of other scripts are left alone."""
    return unicodedata.normalize("NFC", re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFD", text)))


def _variants(word: str, address: bool = False) -> str:
    """A pattern for one word of a name or address in its other spellings."""
    word = unaccent(word).casefold()
    if address:
        for long, short in _SHORT:
            if word in (long, short):
                return f"(?:{long}|{short})"
    if not word.isalpha():
        return re.escape(word)
    body = "".join(
        f"[{re.escape(_LOOKALIKE.get(c, c) + _ACCENTED.get(c, ''))}]" for c in word
    )
    # A plural ("the Arostes"), only for words long enough not to turn into another common word.
    return body + ("(?:e?s)?" if len(word) >= 5 else "")


def handle(email: str) -> str | None:
    """The mailbox name, when it is distinctive enough to identify someone when written alone."""
    local = normalize(email).split("@")[0]
    distinctive = re.search(r"[._\-\d]", local) and len(compact(local)) >= 6 and compact(local) not in _ROLES
    return local if distinctive else None


def normalize(text: str) -> str:
    """NFKC, without invisible format characters, with look-alike letters folded to Latin."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text if unicodedata.category(c) != "Cf"
    )
    dots = functools.partial(re.sub, _DOT, ".", flags=re.I)
    text = _SPOKEN_EMAIL.sub(lambda m: f"{dots(m[1])}@{dots(m[2] or m[3])}", text)
    # Only fold words that mix scripts, so that real Cyrillic or Greek text is left alone.
    return re.sub(
        r"\w+", lambda m: m[0].translate(_CONFUSABLES) if re.search("[A-Za-z]", m[0]) else m[0], text
    )


def compact(text: str) -> str:
    """Letters and digits only, lower case: "P.r-i ya" and "priya" are equal."""
    return "".join(c for c in normalize(text).casefold() if c.isalnum() or unicodedata.category(c)[0] == "M")


def holds(text: str, needle: str) -> bool:
    """Whether needle is a run of whole words of text, run together: "ravi.kant moharil" holds
    "ravikantmoharil", but "Kiran sent" does not hold "kiransen"."""
    tokens = [compact(w) for w in words(text)]
    for i in range(len(tokens)):
        run = ""
        for token in tokens[i:]:
            run += token
            if run == needle:
                return True
            if not needle.startswith(run):
                break
    return False


def phone_digits(phone: str) -> str:
    return re.sub(r"\D", "", normalize(phone))[-10:]


def words(text: str) -> list[str]:
    return re.findall(f"{WORD}+", normalize(text))


def name_parts(name: str) -> list[str]:
    """Parts of a name long enough to stand alone: two letters, not counting vowel signs."""
    return [
        w for w in words(name)
        if sum(unicodedata.category(c)[0] != "M" for c in w) >= 2 and any(c.isalpha() for c in w)
    ]


def valid(kind: str, value: str) -> bool:
    """Whether an identifier is specific enough to search for. Anything vaguer would match everything."""
    text = normalize(value).strip()
    if len(text) > 200 or "[" in text or any(unicodedata.category(c) == "Cc" for c in text):
        return False
    if kind == "name":
        return bool(name_parts(text))
    if kind == "phone":
        return bool(re.fullmatch(r"\+?[\d\s\-.()]+", text)) and len(re.sub(r"\D", "", text)) >= 8
    if kind == "email":
        return bool(EMAIL.fullmatch(text))
    if kind == "address":  # a house or flat number (not just a PIN code) and a word
        tokens = words(text)
        numbered = any(0 < sum(c.isdigit() for c in w) <= 5 for w in tokens)
        worded = any(name_parts(w) and not any(c.isdigit() for c in w) for w in tokens)
        return len(compact(text)) >= 6 and numbered and worded
    return kind == "id" and len(compact(text)) >= 6 and any(c.isdigit() for c in text)


def matcher(kind: str, value: str) -> re.Pattern:
    """A pattern for one identifier, tolerant of case, spacing and punctuation."""
    if kind == "phone":
        digits = r"[\s\-.()]*".join(phone_digits(value))
        body, value = rf"(?<!\d)(?:(?:\+\s*)?91[\s\-.]*|0)?{digits}(?!\d)", phone_digits(value)
    elif kind == "email":
        body = re.escape(normalize(value))
        local = handle(value)
        if local:
            # Also with the dots dropped. A handle with a digit may be spaced out ("Meena S84"); a name-like
            # one may not, or every namesake written "John Smith" would be this mailbox.
            gap = r"[\s._\-]*" if any(c.isdigit() for c in local) else r"[._\-]?"
            parts = gap.join(re.findall(r"[^\W\d_]+|\d+", local))
            body += rf"|(?<![\w.+-])(?:{re.escape(local)}|{parts})(?![\w@+-]|\.\w)"
    else:
        spell = re.escape if kind == "id" else functools.partial(_variants, address=kind == "address")
        inner = rf"(?:(?!{WORD})[\s\S])*".join(map(spell, words(value)))
        body, value = rf"(?<!{WORD}){inner}(?!{WORD})", "".join(words(value))
    if not value:
        raise ValueError("empty identifier")  # an empty pattern would match everywhere
    return re.compile(body, re.I)


def replace(pattern: re.Pattern, replacement: str, text: str) -> tuple[str, int]:
    """Substitute outside tokens only, so that a customer named "Name" cannot corrupt them."""
    chunks, total = _PROTECTED.split(text), 0
    for i in range(0, len(chunks), 2):
        chunks[i], n = pattern.subn(replacement, chunks[i])
        total += n
    return "".join(chunks), total


def named(text: str, live) -> set[str]:
    """Subjects whose phone, email or full name is in the text."""
    return {
        s for s, k, v in live
        if k not in SOFT and (k != "name" or len(words(v)) >= 2) and matcher(k, v).search(text)
    }


def strength(text: str, identifiers: list[tuple[str, str]]) -> str | None:
    """"strong": a phone, email or full name. "soft": only an address or id, which others may share. "weak": only one word of a name,
    which may as well be another person or an ordinary word ("rose")."""
    text = _PROTECTED.sub(" ", normalize(text))
    found = None
    for kind, value in identifiers:
        hit = bool(matcher(kind, value).search(text)) or _disguised(text, kind, value)
        if kind == "name" and len(words(value)) < 2:
            found = found or ("weak" if hit else None)
        elif hit and kind in SOFT:
            found = "soft"
        elif hit:
            return "strong"
        if kind == "name" and any(matcher("part", p).search(text) for p in name_parts(value)):
            found = found or "weak"
    return found


def _disguised(text: str, kind: str, value: str) -> bool:
    """The identifier with its separators changed or dropped, still ending on word boundaries."""
    if kind == "phone":
        digits = phone_digits(value)
        return any(holds(text, prefix + digits) for prefix in ("", "0", "91"))
    needle = compact(unaccent(value))
    if kind == "name" and len(words(value)) > 1 and len(needle) >= 8:  # "PriyaSharma99"
        if any(re.fullmatch(re.escape(needle) + r"\d{1,4}", compact(w)) for w in words(unaccent(text))):
            return True
    return len(needle) >= 6 and holds(unaccent(text), needle)


def mentions(text: str, identifiers: list[tuple[str, str]]) -> bool:
    """Whether text holds any identifier or name part, in any spelling handled here."""
    return strength(text, identifiers) is not None


def leak_reasons(redacted: str, identifiers: list[tuple[str, str]]) -> list[str]:
    """Why already-redacted text still looks personal. Reasons never quote the text."""
    text = normalize(TOKEN.sub(" ", redacted))
    reasons = []
    if EMAIL.search(text) or _OBFUSCATED_EMAIL.search(text):
        reasons.append("email address")
    if _LONG_NUMBER.search(_DATE.sub(" ", text)):
        reasons.append("long number (phone or id)")
    if _PAN.search(text):
        reasons.append("PAN-like id")
    if _SPELLED.search(text):
        reasons.append("number spelled in words")
    if _INTRODUCTION.search(text):
        reasons.append("unregistered name")
    if any(_disguised(text, k, v) for k, v in identifiers):
        reasons.append("disguised known identifier")
    else:
        joined = _SPACED.sub(lambda m: compact(m[0]), text)
        names = [p for k, v in identifiers if k == "name" for p in name_parts(v)]
        if joined != text and any(matcher("part", p).search(joined) for p in names):
            reasons.append("disguised known name")
    return reasons
