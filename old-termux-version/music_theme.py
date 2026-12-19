import os, json, time, colorsys, subprocess, collections
from PIL import Image
IMG = os.path.expanduser("~/.cache/music_art.jpg")
OUT = os.path.expanduser("~/.cache/music_theme.json")
CAVA = os.path.expanduser("~/.config/cava/config")

def dominant():
    im = Image.open(IMG).convert("RGB").resize((48, 48))
    cnt = collections.Counter((r//32, g//32, b//32) for r, g, b in im.getdata())
    best, top = None, 0
    for (r, g, b), n in cnt.items():
        h, s, v = colorsys.rgb_to_hsv((r*32+16)/255, (g*32+16)/255, (b*32+16)/255)
        sc = n * s**1.5 * (v if v > 0.25 else 0)
        if sc > top:
            best, top = h, sc
    return best if best is not None else 0.6

def hexc(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1, s, v)
    return "#%02X%02X%02X" % (int(r*255), int(g*255), int(b*255))

def apply(h):
    stops = [(h, .9, .45), (h, .85, .7), (h+.03, .75, .9), (h+.06, .5, 1), (h+.08, .2, 1)]
    cols = [hexc(*s) for s in stops]
    r, g, b = colorsys.hsv_to_rgb(h, .65, 1)
    json.dump({"acc": [int(r*255), int(g*255), int(b*255)]}, open(OUT, "w"))
    txt = open(CAVA).read().split("[color]")[0]
    txt += "[color]\ngradient = 1\ngradient_count = 5\n"
    for i, c in enumerate(cols, 1):
        txt += "gradient_color_%d = '%s'\n" % (i, c)
    open(CAVA, "w").write(txt)
    subprocess.run(["pkill", "-USR2", "cava"])

last = 0
while True:
    try:
        m = os.path.getmtime(IMG)
        if m != last:
            last = m
            apply(dominant())
    except Exception:
        pass
    time.sleep(1)
