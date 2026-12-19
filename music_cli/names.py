"""Turn messy YouTube titles into a clean song name and artist.

"Poh Di Raat (Full Audio) | Diljit Dosanjh | Latest Punjabi Song 2016 | Speed Records"
    -> ("Poh Di Raat", "Diljit Dosanjh")
"""

import re

_NOISE = re.compile(
    r"\b(official\s*)?(music\s*)?(lyric(al)?\s*)?(video|audio|visuali[sz]er)(\s*song)?\b|"
    r"\bfull\s*(audio|song|video)\b|\blyrics?\b|\blyrical\b|\banimated\b|"
    r"\b(latest|new)\s+(\w+\s+)?(songs?|hits?|tracks?)(\s+(19|20)\d\d)?\b|"
    r"\b(19|20)\d\d\b|\b(hd|4k|hq|mv|m/v|out now|explicit|remastered|remaster)\b|"
    r"\bofficial\b|\b(punjabi|hindi|bollywood|haryanvi|bhojpuri)\s+songs?\b",
    re.I)
_LABEL = re.compile(r"\b(records|recordz|music|studios?|entertainment|films?|series|productions?|vevo|"
                    r"label|media|tv|digital|official|channel|beats|songs)\b", re.I)
_FEAT = re.compile(r"\s+(ft\.?|feat\.?|featuring)\s+", re.I)
_SMALL = {"a", "an", "the", "of", "in", "on", "to", "di", "da", "de", "ke", "ki", "ka", "na", "ne", "te", "and"}


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _similar(a, b):
    a, b = _norm(a), _norm(b)
    return bool(a and b) and (a in b or b in a)


def _tidy(s):
    s = re.sub(r"\s*[\(\[]\s*[\)\]]", "", s)        # empty brackets left behind
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip(" -–—|:,.\"'“”‘’")


def _is_noise(s):
    rest = _NOISE.sub("", s)
    return not re.sub(r"[\W\d_]+", "", rest)


def _case(s):
    """MI AMOR -> Mi Amor (only when the whole thing is shouting)."""
    letters = [c for c in s if c.isalpha()]
    if len(letters) > 3 and all(c.isupper() for c in letters if c.isascii()):
        words = s.lower().split()
        return " ".join(w if (i and w in _SMALL) else w[:1].upper() + w[1:] for i, w in enumerate(words))
    return s


def _strip_brackets(s):
    """Drop (Official Video)-style brackets; keep meaningful ones like (Acoustic Mix)."""
    feats = []

    def repl(m):
        inner = m.group(1)
        if _FEAT.search(" " + inner):
            feats.append(_FEAT.split(" " + inner)[-1].strip())
            return " "
        if _is_noise(inner) or re.match(r"\s*from\b", inner, re.I):
            return " "
        return m.group(0)

    s = re.sub(r"\s*[\(\[]([^\)\]]*)[\)\]]", repl, s)
    return _tidy(s), feats


def split_title(raw, channel=""):
    """(song, artist) from a video title. artist may be "" when it can't be told."""
    raw = (raw or "").strip()
    if not raw:
        return "", ""
    segs = [s.strip() for s in re.split(r"\s*[|‖•]\s*|\s+//\s+", raw) if s.strip()]
    first, rest = segs[0], segs[1:]
    artist = ""

    # "Deewane (Official Video) Navaan Sandhu Ft Bir": the artist follows the noise bracket
    m = re.match(r"^(.*?)\s*[\(\[]([^\)\]]*)[\)\]]\s+(.+)$", first)
    if m and _is_noise(m.group(2)) and not _is_noise(m.group(3)):
        first, artist = m.group(1), m.group(3)

    title, feats = _strip_brackets(first)
    if " - " in title or " – " in title or " — " in title:
        a, b = [x.strip() for x in re.split(r"\s+[-–—]\s+", title, maxsplit=1)]
        if channel and _similar(a, channel):
            title, artist = b, artist or a
        elif channel and _similar(b, channel):
            title, artist = a, artist or b
        elif rest:          # "Mi Amor - Sharn | Meet | ..." : song first
            title, artist = a, artist or b
        else:               # "Navjot Ahuja - Khat" : artist first
            title, artist = b, artist or a
        title, more = _strip_brackets(title)
        feats += more

    title = _tidy(_NOISE.sub(" ", title)) or _tidy(title)

    if not artist:
        for s in rest:
            s2, _ = _strip_brackets(s)
            s2 = _tidy(s2)
            if not s2 or _is_noise(s2) or re.fullmatch(r"[\d\W]+", s2):
                continue
            if channel and _similar(s2, channel) and _LABEL.search(channel):
                continue  # the record label, not the singer
            if _LABEL.search(s2) and len(rest) > 1:
                continue
            artist = s2
            break
    if not artist and channel and not _LABEL.search(channel):
        artist = channel.replace(" - Topic", "").strip()

    artist = _tidy(_FEAT.sub(" ft. ", " " + artist))
    if feats and "ft." not in artist:
        artist = (artist + " ft. " + ", ".join(feats)).strip() if artist else ", ".join(feats)
    return _case(title) or raw, _case(artist)


def display_names(track):
    """What to show for a Track: (song, artist)."""
    if track.track:
        return track.track, track.artist or ""
    if track.local:
        return track.title, track.artist or ""
    title, artist = split_title(track.title, getattr(track, "channel", "") or "")
    return title or track.label(), artist or track.artist or getattr(track, "channel", "") or ""
