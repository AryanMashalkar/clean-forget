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
# A comma is left out: it groups amounts ("1,00,00,000").
_LONG_NUMBER = re.compile(r"\d(?:[\s\-.()/_*|\u00b7\u2022]{0,2}\d){7,}")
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
        str(unicodedata.decimal(c)) if c.isdecimal()
        else "-" if unicodedata.category(c) == "Pd" or c == "\u2212"  # en dash, minus sign and the like
        else c
        for c in text if unicodedata.category(c) != "Cf"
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
    tokens = [compact(w) for w in re.findall(rf"\||{WORD}+", normalize(text))]
    for i in range(len(tokens)):
        run = ""
        for token in tokens[i:]:
            if not token:
                break
            run += token
            if run == needle:
                return True
            if not needle.startswith(run):
                break
    return False


def phone_digits(phone: str) -> str:
    """The number without an Indian trunk or country prefix. Any other number is kept whole: cutting it
    to its last ten digits would make different numbers equal."""
    digits = re.sub(r"\D", "", normalize(phone))
    digits = digits[2:] if digits.startswith("00") else digits
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    return digits[1:] if len(digits) == 11 and digits.startswith("0") else digits


def short_forms(text: str) -> str:
    """An address as one run of letters and digits, with "Road" and "Rd" and the like folded together."""
    short = dict(_SHORT)
    return "".join(short.get(w, w) for w in (compact(unaccent(t)) for t in words(text)))


# Capitalised words that may stand beside a name without being part of it.
_BESIDE = frozenset(
    "a an and ask at but by call client customer dear dr email for from hello hi i if in is mail meet miss mr mrs ms "
    "note of on or please prof remind ring send shri smt sri tell text the to today tomorrow update visit was with "
    "yesterday monday tuesday wednesday thursday friday saturday sunday".split()
)


def extended(text: str, start: int, end: int) -> bool:
    """Whether the name at text[start:end] looks like part of a longer one ("Ravi Kumar Sharma") or of an
    address or handle. Capital letters are the only clue: "ravi kumar sharma" is not noticed."""
    before, after, found = text[:start], text[end:], text[start:end]
    if re.search(r"[^\W_][._@+]$", before) or re.match(r"[._@+][^\W_]", after):
        return True
    for beside in (re.search(rf"({WORD}+)[ \t'’\-]+$", before), re.match(rf"[ \t\-]+({WORD}+)", after)):
        word = beside[1] if beside else ""
        if word[:1].isupper() and word.casefold() not in _BESIDE and (word.istitle() or not found.isupper()):
            return True
    return False


def another_name(text: str, start: int, end: int) -> bool:
    """Whether a full-name match may be somebody else's name: part of a longer one, or written as one
    plain word ("Annmarie" for "Ann Marie"). "#KiranSen" and "KiranSen" still show both words."""
    found = text[start:end]
    if re.fullmatch(f"{WORD}+", found):
        inner_capital = any(c.isupper() for c in found[1:]) and not found.isupper()
        if not inner_capital and not text[:start].endswith("#"):
            return True
    return extended(text, start, end)


def whole_name(text: str, value: str) -> bool:
    """A full name of two words or more, standing on its own somewhere in the text."""
    return len(words(value)) >= 2 and any(
        not another_name(text, *m.span()) for m in matcher("name", value).finditer(text)
    )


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


def handle_matcher(email: str) -> re.Pattern | None:
    """The mailbox name written alone. It reads like ordinary words ("room 101", "summer sale"), so on its
    own it never proves who is meant."""
    local = handle(email)
    if not local:
        return None
    # Also with the dots dropped. A handle with a digit may be spaced out ("Meena S84"); a name-like one may
    # not, or every namesake written "John Smith" would be this mailbox.
    gap = r"[\s._\-]*" if any(c.isdigit() for c in local) else r"[._\-]?"
    parts = gap.join(re.findall(r"[^\W\d_]+|\d+", local))
    return re.compile(rf"(?<![\w.+-])(?:{re.escape(local)}|{parts})(?![\w@+-]|\.\w)", re.I)


def matcher(kind: str, value: str) -> re.Pattern:
    """A pattern for one identifier, tolerant of case, spacing and punctuation."""
    if kind == "phone":
        digits = r"[\s\-.()]*".join(phone_digits(value))
        # Not after another country's code, and not as a piece of a longer hyphenated or dotted number.
        other = "".join(rf"(?<!\+{cc}[\s\-.])" for cc in (r"\d", r"\d\d", r"\d{3}"))
        body = rf"(?<!\d)(?<!\d[\-.]){other}(?:(?:(?:\+|00)\s*)?91[\s\-.]*|0)?{digits}(?![\-.]?\d)"
        value = phone_digits(value)
    elif kind == "email":
        # The whole address only: "raj@x.com" is not inside "dhiraj@x.com", "su.raj@x.com" or "raj@x.com.au".
        body = rf"(?<![\w.+%\-])(?<!\w'){re.escape(normalize(value))}(?![\w\-]|\.\w)"
    else:
        spell = re.escape if kind == "id" else functools.partial(_variants, address=kind == "address")
        inner = rf"(?:(?!{WORD})[\s\S])*".join(map(spell, words(value)))
        body = rf"(?<!{WORD}){inner}(?!{WORD})"
        if kind in SOFT:  # "2/14 Lake View Road" and "AB123456-7" are other flats and other numbers
            body = rf"(?<!\d[\-/]){body}" + (r"(?![\-/.]\d)" if kind == "id" else "")
        value = "".join(words(value))
    if not value:
        raise ValueError("empty identifier")  # an empty pattern would match everywhere
    return re.compile(body, re.I)


def replace(pattern: re.Pattern, replacement: str, text: str, skip=None) -> tuple[str, int]:
    """Substitute outside tokens only, so that a customer named "Name" cannot corrupt them.
    Matches for which skip(chunk, start, end) is true are left alone."""
    chunks, total = _PROTECTED.split(text), 0

    def one(m):
        nonlocal total
        if skip and skip(m.string, *m.span()):
            return m[0]
        total += 1
        return replacement

    for i in range(0, len(chunks), 2):
        chunks[i] = pattern.sub(one, chunks[i])
    return "".join(chunks), total


def named(text: str, live) -> set[str]:
    """Subjects whose phone, email or full name is in the text."""
    return {
        s for s, k, v in live
        if k not in SOFT and (whole_name(text, v) if k == "name" else matcher(k, v).search(text))
    }


def strength(text: str, identifiers: list[tuple[str, str]]) -> str | None:
    """"strong": a phone or email. "name": a full name standing on its own. "soft": only an address or id,
    which others may share. "weak": one word of a name, or a full name that is joined into one word or part
    of a longer one: it may as well be another person or an ordinary word ("rose")."""
    text = _PROTECTED.sub(" ", normalize(text))
    found = None
    for kind, value in identifiers:
        hit = bool(matcher(kind, value).search(text)) or _disguised(text, kind, value)
        if kind == "name" and len(words(value)) < 2:
            found = found or ("weak" if hit else None)
        elif hit and kind in SOFT:
            found = "name" if found == "name" else "soft"
        elif hit and kind == "name":
            if whole_name(text, value) or _spelled_apart(text, value):
                found = "name"
            else:
                found = found or "weak"
        elif hit:
            return "strong"
        if kind == "email" and (alone := handle_matcher(value)) and alone.search(text):
            found = found or "weak"
        if kind == "name" and any(matcher("part", p).search(text) for p in name_parts(value)):
            found = found or "weak"
    return found


def _disguised(text: str, kind: str, value: str) -> bool:
    """The identifier with its separators changed or dropped, still ending on word boundaries."""
    if kind == "phone":
        return bool(matcher(kind, value).search(re.sub(r"[/_*,|\u00b7\u2022]+", " ", text)))
    needle = compact(unaccent(value))
    if kind == "email":  # another well-formed address is another mailbox, however alike
        own = normalize(value).casefold()
        address = r"[\w.+%'\-]+@[\w-]+(?:\.[\w-]+)+"
        text = re.sub(address, lambda m: m[0] if m[0].strip("'").casefold() == own else " | ", text)
    if kind in SOFT:
        text = re.sub(r"(?<=\d)[\-/](?=[^\W_])", "x", text)
    if kind == "name" and len(words(value)) > 1 and len(needle) >= 8:  # "PriyaSharma99"
        if any(re.fullmatch(re.escape(needle) + r"\d{1,4}", compact(w)) for w in words(unaccent(text))):
            return True
    return len(needle) >= 6 and holds(unaccent(text), needle)


def _spelled_apart(text: str, value: str) -> bool:
    """A name typed letter by letter: "K i r a n S e n"."""
    needle = compact(unaccent(value))
    return len(needle) >= 6 and any(compact(m[0]) == needle for m in _SPACED.finditer(unaccent(text)))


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
