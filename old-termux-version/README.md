# The original Termux version

The first version of this player: a `music()` bash function for `~/.bashrc` that ran mpv,
cava and a Python lyrics screen side by side in tmux. Kept here as it was written, for
reference. The current app in [`music_cli`](../music_cli) replaces all of it.

| file | what it did |
| --- | --- |
| `music_function.sh` | the `music()` function: finds the song, starts PulseAudio, opens the tmux panes |
| `music_ui.py` | the lyrics screen: talks to mpv over its socket, fetches synced lyrics from lrclib |
| `music_eq.py` | bass and treble keys for `music_ui.py` |
| `music_resolve.py` | turns a playlist `.txt` into stream links before playing |
| `music_beat.py` | watches cava's bass output and sends a key to tmux on each beat |
| `music_theme.py` | picks a colour from the album art and writes cava's gradient |
| `music_art.py` | draws the album art with chafa (its first lines, the imports and helpers, were never written) |
