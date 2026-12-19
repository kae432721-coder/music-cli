"""Quick checks for the parts that don't need a network or mpv. Run: python -m pytest tests"""

from music_cli.lyrics import clean_title, parse_lrc, Lyrics
from music_cli.roman import romanize
from music_cli.sources import describe_target, is_yt_playlist, yt_id
from music_cli.term import Canvas, clip, swidth, wrap


def test_romanize_hindi():
    assert romanize("पुरी रात चांदनी") == "Puri raat chaandni"
    assert romanize("प्यार") == "Pyaar"
    assert romanize("इश्क़") == "Ishq"


def test_romanize_punjabi():
    assert romanize("ਪੋਹ ਦੀ ਰਾਤ") == "Poh di raat"
    assert romanize("ਤੈਨੂੰ ਪਿਆਰ ਕਰਦਾ ਹਾਂ") == "Tainu pyaar karda haan"
    assert romanize("ਗੱਲਾਂ ਤੇਰੀਆਂ") == "Gallaan teriyaan"


def test_romanize_leaves_latin_alone():
    assert romanize("piano feel") == "piano feel"


def test_clean_title():
    t = "Poh Di Raat (Animated Lyrical) Diljit Dosanjh | Latest Punjabi Song 2026 | New P"
    assert clean_title(t) == "Poh Di Raat Diljit Dosanjh"
    assert clean_title("Blinding Lights [Official Audio]") == "Blinding Lights"


def test_parse_lrc_and_index():
    lines = parse_lrc("[offset:+500]\n[00:01.50][00:10.00]a <00:01.60>b\n[01:02.3]c")
    assert lines == [(1.0, "a b"), (9.5, "a b"), (61.8, "c")]
    ly = Lyrics(lines, True)
    assert ly.index_at(0.5) == -1
    assert ly.index_at(9.6) == 1
    assert ly.index_at(100) == 2


def test_links():
    assert yt_id("https://youtu.be/dQw4w9WgXcQ?si=x") == "dQw4w9WgXcQ"
    assert yt_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDx") == "dQw4w9WgXcQ"
    assert is_yt_playlist("https://www.youtube.com/playlist?list=PL123")
    assert not is_yt_playlist("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ")
    assert describe_target("poh di raat") == ("query", "poh di raat")


def test_text_width_and_canvas():
    assert swidth("日本") == 4
    assert clip("hello world", 8) == "hello w…"
    assert wrap("one two three four", 9) == ["one two", "three", "four"]
    cv = Canvas(6, 1)
    cv.put(0, 0, "日本語")
    assert cv.ch[0][:2] == ["日", ""]


def test_big_letters():
    from music_cli import letters
    for fam, table in letters.FAMILIES.items():
        for ch, rows in table.items():
            assert len(rows) == 3 and len({len(r) for r in rows}) == 1, (fam, ch)
            for scale in (1, 2):
                g = letters._glyphs(ch, scale, fam)
                assert g and len(g[0]) == letters.rows_for(scale), (fam, ch, scale)
                assert len({len(r) for r in g[0]}) == 1, (fam, ch, scale)
    assert letters.width("POH DI RAAT") == 39
    assert letters.width("Café", 1) == letters.width("CAFE", 1)
    assert letters.width("ਪੋਹ") is None and not letters.fits("ਪੋਹ", 100)
    lines = letters.wrap("main baitha haan galli de mod utte", 60, 1, "lyric")
    assert len(lines) == 2 and all(letters.fits(l, 60, 1, "lyric") for l in lines)
    cv = Canvas(40, 5)
    assert letters.draw(cv, 0, 0, "OK", (255, 255, 255)) == 7
    assert "".join(cv.ch[0][:3]) == "╭─╮"


def test_themes():
    from music_cli import theme
    a, b = theme.theme_for_song("x1"), theme.theme_for_song("x1")
    assert a == b and len(a.grad) == 12 and len(a.beat) == 6
    t = theme.default_theme("#F4B23E")
    assert all(0 <= c <= 255 for col in t.grad for c in col)
    # gradients take the short way round the hue wheel: sunset (355 -> 35) never turns green/teal
    from music_cli.color import hue_of, oklch_ramp
    for name in ("sunset", "berry"):
        for col in oklch_ramp(theme.PALETTES[name], 12):
            h = hue_of(col)
            assert not 120 < h < 250, (name, col, h)
