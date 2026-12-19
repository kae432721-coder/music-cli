music() {
    local target="$*"
    [ -z "$target" ] && read -p "Song name, link or playlist: " target
    [ -z "$target" ] && return 1
    [ -f "$HOME/$target.txt" ] && target="$HOME/$target.txt"
    local src=() opts=(--ytdl-format=bestaudio/best)
    if [ -f "$target" ] && [[ "$target" == *.txt ]]; then
        local qs=()
        mapfile -t qs < "$target"
        echo "Getting ${#qs[@]} song(s) ready..."
        python3 ~/music_resolve.py "${qs[@]}" || return 1
        src=(--playlist="$HOME/.cache/queue.m3u"); opts=(--ytdl=no)
    elif [ -f "$target" ] || [[ "$target" =~ ^https?:// ]]; then
        src=("$target")
    else
        src=("ytdl://ytsearch:$target")
    fi
    pulseaudio --start --exit-idle-time=-1 2>/dev/null
    pactl load-module module-sles-sink >/dev/null 2>&1
    tmux kill-session -t music_session 2>/dev/null
    rm -f "$HOME/.mpvsock"
    tmux new-session -d -s music_session -n ui "python3 ~/music_ui.py; tmux kill-session -t music_session"
    tmux new-window -d -t music_session -n mpv mpv --ao=pulse --no-video "${opts[@]}" --af=loudnorm --volume-max=200 --no-terminal --input-ipc-server="$HOME/.mpvsock" --gapless-audio=yes --cache=yes --demuxer-readahead-secs=60 --log-file="$HOME/mpv.log" "${src[@]}"
    tmux split-window -v -p 40 -t music_session:ui "cava; tmux kill-session -t music_session"
    tmux new-window -d -t music_session -n beat "python3 ~/music_beat.py"
    tmux set -t music_session status off
    tmux select-pane -t music_session:ui.0
    tmux attach -t music_session
}
