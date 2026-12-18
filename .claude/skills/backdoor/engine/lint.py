"""Draft checks that do not need a model. A draft that fails here is never shown to the user."""
import re

BANNED = [
    "hope this email finds you", "hope this finds you", "hope you're doing well", "hope you are doing well",
    "i am writing to", "i'm writing to", "i am reaching out", "i'm reaching out", "reaching out to express",
    "express my interest", "keen interest", "passionate", "results-driven", "proven track record", "fast-paced",
    "quick learner", "hard worker", "team player", "synerg", "leverage", "cutting-edge", "game-chang",
    "innovative company", "resonates with me", "aligns with my", "cultural fit", "earliest convenience",
    "would welcome the opportunity", "any opportunities", "pick your brain", "love what you", "love your work",
    "huge fan", "i came across", "i stumbled", "delve", "thrilled", "excited to apply", "to whom it may",
    "dear sir", "dear hiring", "just checking in", "just bumping", "bumping this", "circling back",
    "touch base", "per my last", "in today's", "ever-evolving", "seamless", "esteemed", "kindly",
]
GENERIC_SUBJECT = ["opportunity", "opportunities", "synerg", "job application", "application for", "seeking",
                   "quick question", "introduction", "hello", "hi there", "resume", "cv", "looking for"]
ASK_NUMBER = re.compile(r"\b(10|15|20|30)[ -]?(?:min|mins|minute|minutes)\b", re.I)
NUM = re.compile(r"(?<![\w.])[$₹€£]?\d[\d,]*(?:\.\d+)?\s?(?:%|k\b|m\b|x\b|bn\b|cr\b|ms\b|s\b)?", re.I)
WORDNUM = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
NEW_THING_MIN_WORDS = 8


def clean(text):
    """Plain punctuation: fancy dashes and quotes read as machine-written and garble in some clients."""
    for a, b in {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2026": "...",
                 "\u00a0": " ", "\u2192": "to"}.items():
        text = text.replace(a, b)
    text = re.sub(r"(?<=\d)\s?[\u2013\u2014]\s?(?=\d)", "-", text)
    text = re.sub(r"\s*[\u2013\u2014]\s*", ", ", text)
    return re.sub(r"[ \t]+\n", "\n", text).strip()


def words(text):
    return re.findall(r"[A-Za-z0-9'%$₹€£.,/@:+-]+", text)


def _num_key(s):
    return re.sub(r"[\s,$₹€£]", "", s.lower()).rstrip(".")


def numbers(text):
    out = {_num_key(m.group(0)) for m in NUM.finditer(text)}
    return {n for n in out if n}


def known_numbers(*texts):
    ks = set()
    for t in texts:
        ks |= numbers(t)
        for w, d in WORDNUM.items():
            if re.search(rf"\b{w}\b", t, re.I):
                ks.add(d)
    more = set()
    for k in ks:                       # "40%" also covers a bare "40"
        more.add(re.sub(r"(%|k|m|x|bn|cr|ms|s)$", "", k))
    return ks | more


def shingles(text, n=4):
    w = [x.lower() for x in re.findall(r"[a-z0-9']+", text.lower())]
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def similarity(a, b):
    x, y = shingles(a), shingles(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def lint(msg, *, company, facts, evidence, ban_terms=(), sign_name="", previous=(), first_body=""):
    """msg: {seq, subject, body}. facts/evidence: the texts the draft says it rests on. Returns (errors, warnings)."""
    err, warn = [], []
    seq, subject, body = int(msg["seq"]), msg.get("subject") or "", msg["body"]
    low = body.lower()
    n = len(words(body))
    cap = 120 if seq == 0 else 70
    if n > cap:
        err.append(f"{n} words; the limit is {cap}")
    elif seq == 0 and n > 100:
        warn.append(f"{n} words; under 100 reads better on a phone")
    if n < 12:
        err.append("too short to say anything")
    for p in BANNED:
        if p in low:
            err.append(f'cliche: "{p}"')
    if re.search(r"[\[{<](?:name|company|your|topic|link|x|y|startup)[^\]}>]*[\]}>]", body + subject, re.I):
        err.append("unfilled placeholder")
    if re.search(r"(\*\*|^#+ |^\s*[-*•] )", body, re.M):
        err.append("markdown or bullets; write it like a person types")
    if re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", body + subject):
        err.append("emoji")
    if "!" in subject or body.count("!") > 1:
        err.append("too many exclamation marks")
    q = body.count("?")
    if q > 1:
        err.append(f"{q} questions; ask one thing")
    if seq == 0 and q == 0:
        err.append("no ask; end on one easy yes or no question")
    for t in ban_terms:
        if t and re.search(rf"\b{re.escape(t)}\b", body + " " + subject, re.I):
            err.append(f'your rule: never mention "{t}"')
    # every figure must come from a fact about the person or a source about the startup
    allowed = known_numbers(*facts, *evidence, company)
    scan = ASK_NUMBER.sub(" ", re.sub(r"https?://\S+", " ", body))
    loose = sorted(x for x in numbers(scan)
                   if x not in allowed and re.sub(r"(%|k|m|x|bn|cr|ms|s)$", "", x) not in allowed)
    if loose:
        err.append("numbers with no source: " + ", ".join(loose))
    if sign_name:
        tail = "\n".join(body.strip().splitlines()[-2:]).lower()
        if re.search(rf"^\s*{re.escape(sign_name.lower())}\s*$", tail, re.M):
            err.append("the engine adds the sign-off; remove the name at the end")
    if re.search(r"\b(best|regards|sincerely|cheers|thanks),?\s*$", low):
        err.append("the engine adds the sign-off; remove the closing")
    if seq == 0:
        if not subject:
            err.append("no subject")
        if len(subject) > 60:
            err.append("subject over 60 characters")
        for g in GENERIC_SUBJECT:
            if re.search(rf"\b{re.escape(g)}", subject, re.I):
                err.append(f'generic subject: "{g}"')
        opening = re.sub(r"^\s*(hi|hey|hello)\b[^\n,]*,?\s*", "", body, flags=re.I)
        first = re.split(r"(?<=[.?!])\s+|\n", opening.strip())[0] if opening.strip() else ""
        if re.match(r"(i'm|i am|my name is|i have|i've been)\b", first.strip(), re.I):
            err.append("opens with you; open with them")
        if re.search(r"\b(opt|h-?1b|f-?1|visa|sponsor\w*)\b", subject + " " + first, re.I):
            err.append("visa status never goes in the subject or first line")
        if not facts:
            err.append("cites no fact about you")
        elif not (numbers(scan) & known_numbers(*facts)):
            warn.append("no number from your own work; add one if you have it")
        if not evidence:
            err.append("cites nothing about the startup")
        for other in previous:
            s = similarity(body, other)
            if s > 0.45:
                err.append(f"{int(s * 100)}% the same as an earlier email; founders can tell")
                break
    else:
        if n < NEW_THING_MIN_WORDS:
            err.append("a follow-up must add something new")
        if first_body and similarity(body, first_body) > 0.35:
            err.append("repeats the first email; add something new")
        if re.search(r"(i know you're busy|emailed (you )?(twice|three|several)|haven't heard back|no response)", low):
            err.append("guilt; never mention their silence")
    return err, warn
