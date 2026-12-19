#!/usr/bin/env sh
# music-cli installer for Termux (Android), Linux and macOS.
# Usage: sh install.sh
set -e
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

if [ -n "$TERMUX_VERSION" ] || [ -d /data/data/com.termux/files/usr ]; then
    say "Installing for Termux…"
    pkg install -y python mpv ffmpeg python-numpy python-pillow nodejs pulseaudio termux-api
    pip install -U yt-dlp yt-dlp-ejs || pip install -U --break-system-packages yt-dlp yt-dlp-ejs
    pip install -U . || pip install -U --break-system-packages .

    # share a link to Termux -> it plays
    mkdir -p "$HOME/bin"
    if [ -e "$HOME/bin/termux-url-opener" ] && ! grep -q "music ctl" "$HOME/bin/termux-url-opener"; then
        cp extras/termux-url-opener "$HOME/bin/music-cli-url-opener"
        chmod +x "$HOME/bin/music-cli-url-opener"
        say "You already have ~/bin/termux-url-opener, so share-to-play was saved as"
        say "~/bin/music-cli-url-opener. Call it from your opener to use it."
    else
        cp extras/termux-url-opener "$HOME/bin/termux-url-opener"
        chmod +x "$HOME/bin/termux-url-opener"
    fi
    say "For notification buttons, also install the Termux:API app (F-Droid or Play Store)."
else
    missing=""
    for c in mpv ffmpeg; do have "$c" || missing="$missing $c"; done
    js=""
    for c in deno node bun qjs; do have "$c" && js="$c"; done
    if [ -n "$missing" ] || [ -z "$js" ]; then
        if [ "$(uname)" = "Darwin" ] && have brew; then
            cmd="brew install$missing$( [ -z "$js" ] && printf ' deno')"
        elif have apt-get; then
            cmd="sudo apt-get install -y$missing$( [ -z "$js" ] && printf ' nodejs') python3-venv"
        elif have dnf; then
            cmd="sudo dnf install -y$missing$( [ -z "$js" ] && printf ' nodejs')"
        elif have pacman; then
            cmd="sudo pacman -S --needed$missing$( [ -z "$js" ] && printf ' nodejs')"
        else
            cmd=""
        fi
        if [ -n "$cmd" ]; then
            say "music-cli needs:$missing$( [ -z "$js" ] && printf ' a JavaScript runtime (for YouTube)')"
            printf 'Install them now with: %s ? [Y/n] ' "$cmd"
            read -r ans || ans=n
            case "$ans" in [Nn]*) say "Skipped. Install them yourself, then run: music doctor" ;; *) sh -c "$cmd" ;; esac
        else
            say "Please install:$missing (and Node.js or Deno), then run: music doctor"
        fi
    fi

    py=python3
    have python3 || py=python
    data="${XDG_DATA_HOME:-$HOME/.local/share}/music-cli"
    [ "$(uname)" = "Darwin" ] && data="$HOME/Library/Application Support/music-cli"
    say "Creating the app's Python environment in $data/venv…"
    "$py" -m venv "$data/venv"
    "$data/venv/bin/python" -m pip install -q -U pip
    "$data/venv/bin/python" -m pip install -q -U ".[full]"

    mkdir -p "$HOME/.local/bin"
    link="$HOME/.local/bin/music"
    if [ -e "$link" ] && [ ! -L "$link" ]; then
        say "$link already exists and isn't ours; run music-cli with: \"$data/venv/bin/music\""
    else
        ln -sfn "$data/venv/bin/music" "$link"
    fi
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *)
        say "Add ~/.local/bin to your PATH, e.g.:  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc" ;;
    esac
fi

for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
    if [ -f "$rc" ] && grep -q '^[[:space:]]*music()' "$rc"; then
        say ""
        say "Note: $rc still defines the old music() shell function, which would hide this app."
        say "Delete that function from $rc, then open a new terminal."
    fi
done

say ""
say "Done. Try:  music doctor   then   music kesariya"
