#!/usr/bin/env sh
# music-cli installer for Termux (Android), Linux and macOS.
#
# Works either way:
#   from a downloaded copy of the repo:  sh install.sh
#   on its own, straight from GitHub:    curl -fsSL https://raw.githubusercontent.com/kae432721-coder/music-cli/main/install.sh | sh
set -e

REPO="https://github.com/kae432721-coder/music-cli"
ZIP="$REPO/archive/refs/heads/main.zip"
RAW="https://raw.githubusercontent.com/kae432721-coder/music-cli/main"

say() { printf '%s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }
fail() { say ""; say "Install stopped: $*"; exit 1; }
ask() {  # read an answer from the keyboard even when this script is piped in
    if [ -r /dev/tty ]; then read -r ans < /dev/tty || ans=n; else ans=n; fi
}

here=$(cd "$(dirname "$0")" 2>/dev/null && pwd || echo "")
if [ -n "$here" ] && [ -f "$here/pyproject.toml" ]; then
    local_src="$here"
    say "Installing music-cli from $here"
else
    local_src=""
    say "Installing music-cli from GitHub"
fi

if [ -n "$TERMUX_VERSION" ] || [ -d /data/data/com.termux/files/usr ]; then
    # Termux is a rolling release: installing new packages on top of old ones breaks
    # (e.g. a new ffmpeg needing a newer libplacebo), so bring everything up to date first.
    # The dpkg options keep your own config files and stop prompts from eating this script.
    apt_opts="-y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"
    export DEBIAN_FRONTEND=noninteractive
    say "Updating Termux packages first (Termux needs them all on matching versions)…"
    apt-get update </dev/null || pkg update </dev/null \
        || fail "couldn't reach the Termux package mirrors. Run 'termux-change-repo', then this installer again"
    # shellcheck disable=SC2086
    if ! apt-get $apt_opts full-upgrade </dev/null; then
        dpkg --configure -a </dev/null || true
        # shellcheck disable=SC2086
        if ! apt-get $apt_opts full-upgrade </dev/null; then
            # An earlier partial update can leave ffmpeg (and mpv, which needs it) stuck
            # half-installed: "CANNOT LINK EXECUTABLE ffmpeg: libplacebo.so... not found".
            # Take just those two out, update everything, and install them again below.
            say "ffmpeg and mpv were left half-installed by an earlier update; reinstalling them…"
            dpkg --remove --force-depends mpv ffmpeg </dev/null || true
            # shellcheck disable=SC2086
            apt-get $apt_opts -f full-upgrade </dev/null || apt-get $apt_opts -f install </dev/null \
                || fail "updating Termux packages failed. Run 'pkg upgrade' yourself, then this installer again"
        fi
    fi
    say "Installing the Termux packages…"
    # shellcheck disable=SC2086
    apt-get $apt_opts install python mpv ffmpeg python-numpy nodejs pulseaudio termux-api </dev/null \
        || fail "couldn't install the packages. Run 'pkg upgrade', then this installer again"
    ffmpeg -version >/dev/null 2>&1 \
        || fail "ffmpeg is installed but won't start. Run 'pkg upgrade', then this installer again"
    mpv --version >/dev/null 2>&1 \
        || fail "mpv is installed but won't start. Run 'pkg upgrade', then this installer again"
    pip install -U yt-dlp yt-dlp-ejs || pip install -U --break-system-packages yt-dlp yt-dlp-ejs \
        || fail "pip couldn't install yt-dlp"
    src="${local_src:-music-cli @ $ZIP}"
    pip install -U "$src" || pip install -U --break-system-packages "$src" \
        || fail "pip couldn't install music-cli"
    # pip skips a package whose version didn't change, so always put the newest app code in place
    pip install -q --force-reinstall --no-deps "$src" || pip install -q --force-reinstall --no-deps --break-system-packages "$src" \
        || fail "pip couldn't update music-cli"

    # share a link to Termux -> it plays
    mkdir -p "$HOME/bin"
    opener="$HOME/bin/termux-url-opener"
    target="$opener"
    if [ -e "$opener" ] && ! grep -q "music ctl" "$opener"; then
        target="$HOME/bin/music-cli-url-opener"
        say "You already have ~/bin/termux-url-opener, so share-to-play is saved as"
        say "~/bin/music-cli-url-opener. Call it from your opener to use it."
    fi
    if [ -n "$local_src" ]; then
        cp "$local_src/extras/termux-url-opener" "$target"
    else
        curl -fsSL "$RAW/extras/termux-url-opener" -o "$target" || say "Couldn't download the share-to-play script; skipping it."
    fi
    if [ -f "$target" ]; then chmod +x "$target"; fi
    say "For notification buttons, also install the Termux:API app (F-Droid or Play Store)."
else
    missing=""
    for c in mpv ffmpeg; do if ! have "$c"; then missing="$missing $c"; fi; done
    js=""
    for c in deno node bun qjs; do if have "$c"; then js="$c"; fi; done
    js_pkg=""; js_need=""
    if [ -z "$js" ]; then js_need=" a JavaScript runtime (for YouTube)"; fi
    if [ -n "$missing" ] || [ -z "$js" ]; then
        cmd=""
        if [ "$(uname)" = "Darwin" ] && have brew; then
            if [ -z "$js" ]; then js_pkg=" deno"; fi
            cmd="brew install$missing$js_pkg"
        elif have apt-get; then
            if [ -z "$js" ]; then js_pkg=" nodejs"; fi
            cmd="sudo apt-get install -y$missing$js_pkg python3-venv"
        elif have dnf; then
            if [ -z "$js" ]; then js_pkg=" nodejs"; fi
            cmd="sudo dnf install -y$missing$js_pkg"
        elif have pacman; then
            if [ -z "$js" ]; then js_pkg=" nodejs"; fi
            cmd="sudo pacman -S --needed$missing$js_pkg"
        fi
        if [ -n "$cmd" ]; then
            say "music-cli needs:$missing$js_need"
            printf 'Install them now with: %s ? [Y/n] ' "$cmd"
            ask
            case "$ans" in [Nn]*) say "Skipped. Install them yourself, then run: music doctor" ;; *) sh -c "$cmd" ;; esac
        else
            say "Please install:$missing$js_need, then run: music doctor"
        fi
    fi

    py=python3
    if ! have python3; then py=python; fi
    if ! have "$py"; then fail "Python 3 isn't installed."; fi
    data="${XDG_DATA_HOME:-$HOME/.local/share}/music-cli"
    if [ "$(uname)" = "Darwin" ]; then data="$HOME/Library/Application Support/music-cli"; fi
    say "Setting up the app's Python environment in $data/venv…"
    if [ ! -x "$data/venv/bin/python" ]; then
        "$py" -m venv "$data/venv" \
            || fail "couldn't create a Python environment (on Debian/Ubuntu: sudo apt install python3-venv)"
    fi
    "$data/venv/bin/python" -m pip install -q -U pip
    if [ -n "$local_src" ]; then src="$local_src[full]"; else src="music-cli[full] @ $ZIP"; fi
    "$data/venv/bin/python" -m pip install -U "$src" || fail "pip couldn't install music-cli (see the message above)"
    # pip skips a package whose version didn't change, so always put the newest app code in place
    "$data/venv/bin/python" -m pip install -q --force-reinstall --no-deps "$src" || fail "pip couldn't update music-cli"
    "$data/venv/bin/python" -m music_cli --version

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
say "Done. Open a new terminal, then try:  music doctor   and   music kesariya"
