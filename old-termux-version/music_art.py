def fetch(path):
    if path.startswith("ytdl://"):
        path = path[7:]
    if path.startswith("ytsearch:"):
        path = "ytsearch1:" + path[9:]
    r = subprocess.run(["yt-dlp", "--no-playlist", "--print", "id", path],
                       capture_output=True, text=True, timeout=60)
    vid = r.stdout.strip().split("\n")[0]
    if not vid:
        return False
    urllib.request.urlretrieve("https://i.ytimg.com/vi/%s/mqdefault.jpg" % vid, IMG)
    return True

def draw():
    c, r = shutil.get_terminal_size()
    cmd = ["chafa", "-f", "symbols"] + STYLE + ["-s", "%dx%d" % (c, r - 1), IMG]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    print("\033[H\033[J" + out, end="", flush=True)

last = ok = size = None
print("\033[?25l", end="")
while True:
    t = get("media-title")
    if t and t != last and get("duration"):
        last = t
        print("\033[H\033[J loading art...", end="", flush=True)
        try:
            ok = fetch(get("path") or "")
        except Exception:
            ok = False
        if not ok:
            print("\033[H\033[J no art", end="", flush=True)
        size = None
    sz = shutil.get_terminal_size()
    if ok and sz != size:
        size = sz
        draw()
    time.sleep(1)
