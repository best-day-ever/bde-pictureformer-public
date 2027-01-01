#!/bin/zsh
# Finder launcher. Arguments bypass the dialogs for Terminal use.
set -eu
umask 077
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONPATH
script="${0:A:h}/develop.py"
if (( $# == 0 )); then
  kind=$(osascript -e 'button returned of (display dialog "Open a clip or still in Pictureformer" buttons {"Cancel", "Sequence folder", "File"} default button "File" cancel button "Cancel")') || exit 0
  if [[ "$kind" == "Sequence folder" ]]; then
    clip=$(osascript -e 'POSIX path of (choose folder with prompt "Choose one numbered RAW or EXR sequence")') || exit 0
  else
    clip=$(osascript -e 'POSIX path of (choose file with prompt "Choose ARRIRAW (ARI, ARX or MXF), Phantom CINE, camera RAW or RGB EXR")') || exit 0
  fi
  set -- "$clip"
  if [[ -d "$clip" || "${clip:e:l}" == (mxf|cine) ]]; then
    frame=$(osascript -e 'text returned of (display dialog "Start at frame (first frame is 0)" default answer "0")') || exit 0
    set -- "$@" --frame "$frame"
  fi
fi
echo "Press Control-C here to close."
exec uv run --script "$script" "$@"
