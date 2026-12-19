# music-cli

Type `music kesariya` in your terminal and it plays, with the line being sung in big
letters and a visualizer that changes colour on every beat. Works the same in Termux on
Android and in the terminal on Linux, macOS and Windows.

![Laptop terminal](docs/laptop.png)

<img src="docs/phone.png" width="320" alt="Termux on a phone">

The three layouts on a phone: Stage, Sing and Split.

![Stage, Sing and Split](docs/layouts.png)

## What it does

- Plays a **song name**, a **YouTube link or playlist**, a **local file or folder**, or a
  **playlist file** (`.txt` with one song or link per line, or `.m3u`)
- **Synced lyrics** from lrclib.net. Hindi and Punjabi lyrics are shown in Roman letters
  ("Puri raat chaandni"), so they read right in any terminal font
- **Big letters**: the song title in thin rounded line letters and the lyric being sung
  in thick narrow ones. They're drawn with box-drawing characters (the ones terminals use
  for borders), so they work in any terminal font, Termux included
- **Three layouts**, switch with `c`: **Stage** (the whole screen changes colour on the
  beat), **Sing** (lyrics in the middle, bars underneath) and **Split** (words on one side,
  bars on the other; stacked on a phone)
- **Visualizer**: gradient bars or a smooth wave. Each song gets its own colour gradient,
  and on every kick the background jumps to a new colour, then settles back when the
  song goes quiet
- **Queue**: see what's next, jump, reorder, remove, and search YouTube to add songs while playing
- **Autoplay** keeps going with similar songs when your queue ends
- **Likes and history**: press `l` to like; `music liked` plays them back
- **Offline**: press `d` to save the current song, or `music -d <playlist>` to save many.
  Saved songs play from your device next time
- **Gapless**: the next song is loaded early, so there's no pause between tracks
- **Termux extras**: notification with play/pause/next buttons, and share a link from
  the YouTube app to Termux to play it

## Install (one command)

**Termux (Android)**

```sh
curl -fsSL https://raw.githubusercontent.com/kae432721-coder/music-cli/main/install.sh | sh
```

(Termux comes with curl. If yours doesn't, run `pkg install curl` first.)

**Linux / macOS**

```sh
curl -fsSL https://raw.githubusercontent.com/kae432721-coder/music-cli/main/install.sh | sh
```

**Windows (PowerShell or Windows Terminal)**

```powershell
irm https://raw.githubusercontent.com/kae432721-coder/music-cli/main/install.ps1 | iex
```

Open a new terminal when it finishes. To update later, run the same command again.

What the installer does:

- **Termux**: first updates your Termux packages (Termux breaks if old and new packages
  are mixed; your own config files are kept), then installs mpv, ffmpeg, numpy,
  Node.js, PulseAudio and termux-api with `pkg`, installs the app with pip, and sets up
  share-to-play. For notification buttons,
  also install the **Termux:API** app. If you had the old `music()` function in
  `~/.bashrc`, delete it so it doesn't hide the new command.
- **Linux / macOS**: offers to install mpv, ffmpeg and a JavaScript runtime with your
  package manager, then sets up the app in its own Python environment and links `music`
  into `~/.local/bin`.
- **Windows**: installs mpv, ffmpeg and Deno with winget (skipping any you already have),
  sets up the app in its own Python environment, and adds a `music` command. mpv doesn't
  need to be on your PATH; the app finds it where its installer put it. Windows Terminal
  is recommended; the old console window can't draw the wave style.

Prefer a copy of the code? Clone the repo and run `sh install.sh` (or `.\install.ps1`)
inside it.

Then check everything is in place:

```sh
music doctor
```

## Use

```sh
music kesariya                      # search and play
music https://youtu.be/...          # a video or a playlist link
music ~/Music                       # a folder
music chill                         # ~/chill.txt or a saved playlist named chill
music liked                         # your liked songs
music -s chill                      # shuffled
music -d chill                      # download a playlist for offline
music history                       # what you played recently
```

Control a running player from another terminal (or a script, a shortcut, a widget):

```sh
music ctl toggle | next | prev | like | status
music ctl add "song name"          # add to the queue
music ctl playnow "https://..."    # play right away
```

### Keys

| key | action | key | action |
| --- | --- | --- | --- |
| `space` | play / pause | `u` or `tab` | queue |
| `←` `→` | back / forward 5 s | `/` | search and add |
| `0`–`9` | jump to 0–90 % | `l` | like / unlike |
| `n` `p` | next / previous | `d` | download for offline |
| `↑` `↓` `+` `-` | volume | `r` | repeat: off, all, one |
| `m` | mute | `s` | shuffle up next |
| `v` | visualizer: bars, wave, off | `f` | on beats: colour change, glow, off |
| `c` | layout: Stage, Sing, Split | | |
| `b` `B` | bass down / up | `t` `T` | treble down / up |
| `e` | reset bass and treble | `[` `]` | lyrics earlier / later |
| `?` | all keys | `q` | quit |

In the queue: `enter` plays, `x` removes, `J` / `K` move a song down / up.
In search: `enter` plays next, `tab` adds to the end. You can also paste a link anywhere
to queue it next.

## Settings

The settings file is created on first run (`music doctor` shows where). Useful ones:

| setting | default | what it does |
| --- | --- | --- |
| `layout` | `stage` | `stage`, `sing` or `split` |
| `big_text` | `true` | `false` shows the title and lyrics in normal text |
| `viz_style` | `bars` | `bars`, `wave` or `off` |
| `beat_style` | `cycle` | on beats: `cycle` (new colour each kick), `glow` (soft) or `off` |
| `romanize` | `true` | Hindi / Punjabi lyrics in Roman letters |
| `autoplay` | `true` | similar songs after the queue ends |
| `normalize` | `true` | even out loudness between songs |
| `accent` | `null` | e.g. `"#F4B23E"` to build every song's colours from one colour |
| `terminal_bg` | `null` | your terminal's background, e.g. `"#3A2F29"`, if the glow looks off |
| `color` | `auto` | `truecolor` or `256` if colours look wrong |
| `lyrics_offset` | `0` | seconds; `[` and `]` change it while playing |
| `download_format` | `original` | `original` (Opus/M4A) or `mp3` |
| `download_dir` | | where downloads go (default `~/Music/music-cli`; on Termux `~/storage/music/music-cli` after `termux-setup-storage`) |
| `audio_output` | | an mpv `--ao` value if you have no sound |
| `fps` | `30` | lower it on a slow phone |

## How it works

`mpv` plays the audio in the background and the app talks to it over mpv's IPC
(a Unix socket, or a named pipe on Windows). `yt-dlp` finds songs and reads YouTube.
For the visualizer, `ffmpeg` decodes the same song (from mpv's cache, so nothing is
downloaded twice) into band levels and beat times, which are matched to the playback
time, so it stays in sync on every OS without capturing system audio. Everything is
drawn with plain terminal escape codes, with no curses and no tmux.

## Troubleshooting

- **A YouTube song won't load**: update yt-dlp (`pip install -U yt-dlp yt-dlp-ejs`, or
  re-run the installer) and make sure `music doctor` shows a JavaScript runtime.
- **Termux says `CANNOT LINK EXECUTABLE "ffmpeg"`** or `ffmpeg`/`mpv` "not fully installed":
  an earlier update was left half done. Run the install command again; it updates all
  Termux packages and reinstalls ffmpeg and mpv. Running `pkg upgrade` fixes it too.
- **No sound in Termux**: the app starts PulseAudio for you. If it still fails, set
  `"audio_output": "opensles"` in the settings.
- **`music doctor` says mpv isn't found** (Windows): run the installer again, or set
  `"mpv_path"` in the settings to the full path of `mpv.exe`.
- **Colours look wrong** (macOS Terminal.app, older terminals): set `"color": "256"`.
- **Lyrics are early or late**: press `[` or `]` while the song plays.
- **Big letters look broken or have gaps**: your terminal font is missing box-drawing
  characters. Pick a font that has them (Cascadia Mono, JetBrains Mono, DejaVu Sans
  Mono, Termux's default) or set `"big_text": false`.
