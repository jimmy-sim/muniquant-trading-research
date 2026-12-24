#!/bin/zsh
# Run from the project root even when launched from Finder.
cd -- "${0:A:h:h}" || exit 1
exec python3 -m mq.flight
