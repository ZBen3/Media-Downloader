"""Decide whether a search result really is the song we want."""

import re
import unicodedata
from collections import Counter

from .models import Candidate, Track

# At or above ACCEPT a result is downloaded without asking. At or above SURE
# there is no point searching further sources.
ACCEPT = 0.78
SURE = 0.90

# A different recording, not just a different label for the same one.
_VARIANTS = {
    "remix": r"\b(?:re)?mix(?:ed)?\b|\bbootleg\b|\bmashup\b",
    "live": r"\blive\b|\bin concert\b",
    "cover": r"\bcover(?:ed)?\b|\btribute\b|\bin the style of\b",
    "karaoke": r"\bkaraoke\b|\bbacking track\b",
    "instrumental": r"\binstrumental\b",
    "acoustic": r"\bacoustic\b|\bunplugged\b|\bstripped\b",
    "fast": r"\bsped up\b|\bspeed up\b|\bfast(?:er)? version\b|\bnightcore\b",
    "slow": r"\bslowed\b|\bslow version\b|\breverb\b",
    "effect": r"\b8d\b|\bbass boosted\b",
    "demo": r"\bdemo\b",
    "rerecorded": r"\btaylors version\b|\bre ?record(?:ed|ing)\b",
    "loop": r"\b\d+ hours?\b|\bloop(?:ed)?\b",
    "reaction": r"\breaction\b|\btutorial\b|\blesson\b",
}

_NOISE = re.compile(
    r"\b(?:official|music|lyrics?|audio|video|visuali[sz]er|hd|hq|4k|mv|m v|"
    r"remaster(?:ed)?|explicit|clean|original mix|original|version|topic|vevo|"
    r"single|album|radio edit|mono|stereo|bonus track|(?:19|20)\d\d)\b"
)
# A guest's name ends at a dash or bracket: "A feat. B - Title (C Remix)".
_FEAT = re.compile(r"[\(\[]\s*(?:feat|ft|featuring|with)\b[^\)\]]*[\)\]]|"
                   r"(?<=\s)(?:feat|ft|featuring)\b.*?(?=\s+[-–—]\s|\s*[\(\[]|$)", re.I)


def normalize(text: str) -> str:
    """Lowercase, drop accents and punctuation, keep every script's letters."""
    text = unicodedata.normalize("NFKD", text or "").casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("&", " and ").replace("'", "").replace("’", "")
    return re.sub(r"\bpt\b", "part", " ".join(re.sub(r"[\W_]+", " ", text).split()))


def clean_title(title: str) -> str:
    """The title as you would type it into a search box."""
    title = _FEAT.sub("", title).strip() or title
    title = re.sub(r"\s+-\s+(?:\d{4}\s+)?(?:digital\s+)?remaster(?:ed)?.*$", "", title, flags=re.I)
    return title.strip()


def variants(text: str) -> set[str]:
    # "Original Mix" and "Album Mix" name the normal recording, not a remix.
    text = re.sub(r"\b(?:original|album|single) mix\b", " ", normalize(text))
    return {name for name, pattern in _VARIANTS.items() if re.search(pattern, text)}


def _core(text: str) -> list[str]:
    words = normalize(clean_title(text))
    return _NOISE.sub(" ", words).split() or words.split()


def _title_score(track: Track, cand: Candidate) -> float:
    want, got = _core(track.title), _core(cand.title)
    if not want or not got:
        return float(normalize(track.title) == normalize(cand.title))
    want_joined, got_joined = "".join(want), "".join(got)
    if want_joined == got_joined:
        return 1.0
    # Video titles usually read "Artist - Title": ignore the artist's words.
    artist_words = {w for a in track.artists for w in normalize(a).split()} - set(want)
    rest = [w for w in got if w not in artist_words] or got
    recall = sum(w in rest for w in want) / len(want)
    # Scripts without spaces between words have to be compared as one string.
    if not want_joined.isascii() and want_joined in got_joined:
        recall = 1.0
    precision = min(1.0, sum(w in want for w in rest) / len(rest)) if recall < 1 or want_joined.isascii() else 1.0
    return 0.75 * recall + 0.25 * precision


def _same_title(track: Track, cand: Candidate) -> bool:
    """False when a word or number that matters is missing or extra: "Love Me"
    and "Love Me Not" look alike to a score but are different songs."""
    want, got = Counter(_core(track.title)), Counter(_core(cand.title))
    joined = "".join(_core(track.title))
    if joined == "".join(_core(cand.title)) or (not joined.isascii() and joined in "".join(_core(cand.title))):
        return True
    if want - got:
        return False
    extra = got - want
    if any(w.isdigit() for w in extra):
        return False
    if cand.source != "ytmusic":  # video titles add descriptions in brackets
        extra = Counter(_core(re.sub(r"[\(\[].*?[\)\]]", " ", cand.title))) - want
    return not set(extra) - {w for a in track.artists for w in normalize(a).split()}


def _artist_score(track: Track, cand: Candidate) -> float:
    if not track.artists:
        return 1.0
    credit = normalize(" ".join(cand.artists))
    everything = f"{credit} {normalize(cand.title)}"
    words, squashed = set(everything.split()), credit.replace(" ", "")

    def found(artist: str) -> float:
        name = re.sub(r"^the ", "", normalize(artist))
        if not name:
            return 0.0
        joined = name.replace(" ", "")
        if f" {name} " in f" {everything} " or (len(joined) > 3 and joined in squashed):
            return 1.0
        if not name.isascii() and joined in everything.replace(" ", ""):
            return 1.0
        parts = name.split()
        return 0.6 * sum(p in words for p in parts) / len(parts)

    return max([found(track.artists[0])] + [0.85 * found(a) for a in track.artists[1:]])


def score(track: Track, cand: Candidate) -> float:
    """0 to 1: how sure we are that `cand` is `track`."""
    title, artist = _title_score(track, cand), _artist_score(track, cand)

    if track.duration and cand.duration:
        off = abs(track.duration - cand.duration)
        length = max(0.0, 1 - max(0.0, off - 3) / 17)
        total = 0.45 * title + 0.30 * artist + 0.25 * length
        if off > 20:
            total = min(total, 0.55)
    else:
        total = 0.60 * title + 0.40 * artist
        if track.duration:
            total = min(total, 0.85)

    if title < 0.6:
        total = min(total, 0.6)
    if artist < 0.6 or not _same_title(track, cand):
        total = min(total, 0.7)

    wanted, offered = variants(track.title), variants(cand.title)
    if wanted != offered:
        total *= 0.7

    # Small nudges that only matter between otherwise equal results.
    if cand.source != "ytmusic":
        total -= 0.03
    if track.explicit is not None and cand.explicit is not None and track.explicit != cand.explicit:
        total -= 0.04
    if track.album and cand.album and normalize(track.album) != normalize(cand.album):
        total -= 0.01
    return round(max(0.0, total), 3)


def rank(track: Track, candidates: list[Candidate]) -> list[Candidate]:
    for c in candidates:
        c.score = score(track, c)
    return sorted(candidates, key=lambda c: c.score, reverse=True)
