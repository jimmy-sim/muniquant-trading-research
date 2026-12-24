# Engineering log

## Through Challenge 8

- Added chronological strategy comparisons that set the shortlist before
  revealing the last historical period. Replays account for spreads, fill
  delays, position size and completed trades.
- Added checks for deteriorating signals and for rules that depend on one
  trade. A weekday control tests whether conditioning on opening news adds
  information. Separate replays test the effect of personal API delays.
- Added explicit personal and bot account modes. Personal access requires
  exclusive control and fresh account checks. Offline tests cover missing
  fields, unexpected orders, conflicting positions and lost replies.
- Added independent post-round reviews and a record of which changes reached
  the private repository. Original market data and session records stay local.
