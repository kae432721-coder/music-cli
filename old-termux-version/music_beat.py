import subprocess, os, time
cfg = os.path.expanduser("~/.config/cava/beat.conf")
p = subprocess.Popen(["cava", "-p", cfg], stdout=subprocess.PIPE, text=True)
avg = 0
last = 0
n = 0
for line in p.stdout:
    try:
        v = [int(x) for x in line.strip().strip(";").split(";")]
        bass = (v[0] + v[1]) / 2
    except Exception:
        continue
    now = time.time()
    if bass > 35 and bass > avg * 1.5 and now - last > 0.5:
        last = now
        subprocess.run(["tmux", "send-keys", "-t", "music_session:ui.1", "b"])
    avg = avg * 0.9 + bass * 0.1
    n += 1
    if n % 60 == 0 and subprocess.run(["tmux", "has-session", "-t", "music_session"], capture_output=True).returncode:
        p.kill()
        break
