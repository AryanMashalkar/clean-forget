"""Finding identifiers in free text: normalisation, matchers and a fail-closed leak detector.

This is pattern matching, not understanding. See README "What the detector cannot catch".
"""

import re
import unicodedata

# Look-alike letters that would let "Рriya" (Cyrillic Er) slip past a Latin match.
_CONFUSABLES = str.maketrans("АВЕКМНОРСТХаеорсухіІ", "ABEKMHOPCTXaeopcyxiI")
TOKEN = re.compile(r"\[(s_[0-9a-f]{12}):[a-z]+\]")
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
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    # Only fold words that mix scripts, so that real Cyrillic or Greek text is left alone.
    return re.sub(
        r"\w+", lambda m: m[0].translate(_CONFUSABLES) if re.search("[A-Za-z]", m[0]) else m[0], text
    )


def compact(text: str) -> str:
    """Letters and digits only, lower case: "P.r-i ya" and "priya" are equal."""
    return "".join(c for c in normalize(text).casefold() if c.isalnum() or unicodedata.category(c)[0] == "M")


def phone_digits(phone: str) -> str:
    return re.sub(r"\D", "", normalize(phone))[-10:]


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalize(text), re.UNICODE)


def matcher(kind: str, value: str) -> re.Pattern:
    """A pattern for one identifier, tolerant of case, spacing and punctuation."""
    if kind == "phone":
        digits = r"[\s\-.()]*".join(phone_digits(value))
        return re.compile(rf"(?<!\d)(?:(?:\+\s*)?91[\s\-.]*|0)?{digits}(?!\d)")
    if kind == "email":
        return re.compile(re.escape(normalize(value)), re.I)
    body = r"[\W_]*".join(map(re.escape, words(value)))
    return re.compile(rf"(?<![^\W_]){body}(?![^\W_])", re.I)


def replace(pattern: re.Pattern, replacement: str, text: str) -> tuple[str, int]:
    """Substitute outside tokens only, so that a customer named "Name" cannot corrupt them."""
    chunks, total = re.split(r"(\[s_[0-9a-f]{12}:[a-z]+\])", text), 0
    for i in range(0, len(chunks), 2):
        chunks[i], n = pattern.subn(replacement, chunks[i])
        total += n
    return "".join(chunks), total


def mentions(text: str, identifiers: list[tuple[str, str]]) -> bool:
    """Whether text holds any (kind, value) identifier, or a name part, in any spelling handled here."""
    text = normalize(text)
    squeezed = compact(TOKEN.sub(" ", text))
    for kind, value in identifiers:
        if matcher(kind, value).search(text):
            return True
        if kind == "name":
            if any(len(part) >= 3 and matcher("part", part).search(text) for part in words(value)):
                return True
        needle = phone_digits(value) if kind == "phone" else compact(value)
        if len(needle) >= 6 and needle in squeezed:
            return True
    return False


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
    squeezed = compact(text)
    if any(len(compact(v)) >= 6 and compact(v) in squeezed for _, v in identifiers):
        reasons.append("disguised known identifier")
    else:
        joined = _SPACED.sub(lambda m: compact(m[0]), text)
        names = [p for k, v in identifiers if k == "name" for p in words(v) if len(p) >= 3]
        if joined != text and any(matcher("part", p).search(joined) for p in names):
            reasons.append("disguised known name")
    return reasons
