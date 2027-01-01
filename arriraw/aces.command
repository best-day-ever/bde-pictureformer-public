#!/bin/zsh
# Open one RAW still with the installed RAWtoACES and built-in ACES Studio configuration.
set -eu
umask 077
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if (( $# == 0 )); then
  clip=$(osascript -e 'POSIX path of (choose file with prompt "Choose a RAW still to develop in ACEScg")') || exit 0
  set -- "$clip"
fi
exec "${0:A:h:h}/pictureformer" ui "$@" --to ACEScg
