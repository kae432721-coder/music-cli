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
