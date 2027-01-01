#!/bin/zsh
# Finder asks for the main settings. Terminal arguments pass straight through.
set -eu
umask 077
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONPATH
script="${0:A:h}/encode.py"
if (( $# )); then
  exec uv run --script "$script" "$@"
fi
kind=$(osascript -e 'button returned of (display dialog "Encode scene-linear RGB from a render" buttons {"Cancel", "Sequence folder", "One EXR"} default button "One EXR" cancel button "Cancel")') || exit 0
if [[ "$kind" == "Sequence folder" ]]; then
  source_path=$(osascript -e 'POSIX path of (choose folder with prompt "Choose one numbered EXR sequence")') || exit 0
else
  source_path=$(osascript -e 'POSIX path of (choose file with prompt "Choose a linear RGB or RGBA EXR")') || exit 0
fi
choose_value() {
  osascript - "$@" <<'APPLESCRIPT'
on run argv
  set answer to choose from list (items 2 thru -1 of argv) with prompt (item 1 of argv) default items {item 2 of argv}
  if answer is false then error number -128
  return item 1 of answer
end run
APPLESCRIPT
}
space=$(choose_value "Linear input colour space. Camera bypasses the colour model." linear-srgb acescg awg3 camera) || exit 0
fps=$(choose_value "Project rate, non-drop" 24 25 24000/1001 30 30000/1001) || exit 0
reel=$(osascript -e 'text returned of (display dialog "Virtual reel, up to 7 letters or digits" default answer "SYN001")') || exit 0
destination=$(osascript -e 'POSIX path of (choose folder with prompt "A new subfolder will hold the RAW files and settings")') || exit 0
output="${destination%/}/Synthetic-dng-$(date +%Y%m%d-%H%M%S)"
uv run --script "$script" "$source_path" "$output" --format dng --space "$space" --fps "$fps" --reel "$reel"
open "$output"
