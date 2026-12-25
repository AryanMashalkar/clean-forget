"""Finding identifiers in free text: normalisation, matchers and a fail-closed leak detector.

This is pattern matching, not understanding. See README "What the detector cannot catch".
"""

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
_PROTECTED = re.compile(rf"({_TOKEN}|\[name\]|\[erased\])")
# Python's \w leaves out combining marks, which would shatter Hindi (and most Indic) words.
_MARKS = "".join(c for c in map(chr, range(sys.maxunicode + 1)) if unicodedata.category(c)[0] == "M")
WORD = rf"(?:[^\W_]|[{_MARKS}])"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_OBFUSCATED_EMAIL = re.compile(r"[\w.+-]+\s*[\[(]\s*at\s*[\])]\s*[\w-]+", re.I)
# "P r i y a" or "P.r.i.y.a": single letters kept apart to dodge matching.
_SPACED = re.compile(r"(?<![^\W_])(?:[^\W\d_][\s.\-_*]+){2,}[^\W\d_](?![^\W_])")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_LONG_NUMBER = re.compile(r"\d(?:[\s\-.()/_*]{0,2}\d){7,}")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_SPELLED = re.compile(r"(?:\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b[\s,\-]*){6,}", re.I)
_INTRODUCTION = re.compile(
    r"\b(?:(?:Mr|Mrs|Ms|Dr|Shri|Smt)\b\.?|(?i:my name is|i am|i'm|this is|customer named))\s+[A-Z][a-z]{2,}"
)


def normalize(text: str) -> str:
    """NFKC, without invisible format characters, with look-alike letters folded to Latin."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text if unicodedata.category(c) != "Cf"
    )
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
    return kind in KINDS and len(compact(text)) >= (6 if kind == "address" else 4)


def matcher(kind: str, value: str) -> re.Pattern:
    """A pattern for one identifier, tolerant of case, spacing and punctuation."""
    if kind == "phone":
        digits = r"[\s\-.()]*".join(phone_digits(value))
        body, value = rf"(?<!\d)(?:(?:\+\s*)?91[\s\-.]*|0)?{digits}(?!\d)", phone_digits(value)
    elif kind == "email":
        body = re.escape(normalize(value))
    else:
        inner = rf"(?:(?!{WORD})[\s\S])*".join(map(re.escape, words(value)))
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


def strength(text: str, identifiers: list[tuple[str, str]]) -> str | None:
    """"strong": a phone, email, address, id or full name. "weak": only one word of a name,
    which may as well be another person or an ordinary word ("rose")."""
    text = _PROTECTED.sub(" ", normalize(text))
    found = None
    for kind, value in identifiers:
        hit = bool(matcher(kind, value).search(text)) or _disguised(text, kind, value)
        if kind == "name" and len(words(value)) < 2:
            found = "weak" if hit else found
        elif hit:
            return "strong"
        if kind == "name" and any(matcher("part", p).search(text) for p in name_parts(value)):
            found = "weak"
    return found


def _disguised(text: str, kind: str, value: str) -> bool:
    """The identifier with its separators changed or dropped, still ending on word boundaries."""
    if kind == "phone":
        digits = phone_digits(value)
        return any(holds(text, prefix + digits) for prefix in ("", "0", "91"))
    needle = compact(value)
    return len(needle) >= 6 and holds(text, needle)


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
