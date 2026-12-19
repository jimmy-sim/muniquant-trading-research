#!/bin/zsh
# Start beside this file even when launched from Finder.
cd -- "${0:A:h}" || exit 1
exec python3 -m mq.flight
