import sys, subprocess, os
from concurrent.futures import ThreadPoolExecutor
OUT = os.path.expanduser("~/.cache/queue.m3u")
os.makedirs(os.path.dirname(OUT), exist_ok=True)

def get(q):
    q = q.replace("ytdl://ytsearch:", "").strip()
    if os.path.isfile(q):
        return (os.path.basename(q), q)
    if not q.startswith("http"):
        q = "ytsearch1:" + q
    r = subprocess.run(["yt-dlp", "-f", "bestaudio/best", "--no-playlist", "--print", "title", "--print", "urls", q], capture_output=True, text=True)
    v = r.stdout.strip().split("\n")
    return (v[0], v[1]) if len(v) >= 2 and v[1].startswith("http") else None

qs = [l.strip() for l in sys.argv[1:] if l.strip() and not l.startswith("#")]
with ThreadPoolExecutor(5) as ex:
    res = list(ex.map(get, qs))
with open(OUT, "w") as f:
    f.write("#EXTM3U\n")
    for q, r in zip(qs, res):
        if r:
            f.write("#EXTINF:-1,%s\n%s\n" % (r[0].replace("\n", " "), r[1]))
        else:
            print("skipped:", q)
print(sum(1 for r in res if r), "of", len(qs), "ready")
sys.exit(0 if any(res) else 1)
