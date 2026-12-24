# When can I trade the news?

I use this exercise to check that I’m measuring returns from the first possible fill. It runs offline on 120 synthetic earnings announcements.

From the repo root, run `python3 -m mq.flight` or open `training/Flight.command` on macOS.

| Hour after the announcement | 1 | 2 | 3 | 4 |
| --- | ---: | ---: | ---: | ---: |
| Mean return for that hour (bp) | +120 | +35 | +10 | −8 |

I enter at the end of hour 1 and pay 20 bp per round trip. Which exit looks best after costs? What if both fills arrive an hour late?

1. Check the arithmetic and compare exits on the last 40 days. Those days also contributed to the means above.
2. Save a rule, forecast and alternative before revealing ten new days. Repeating the exercise uses the same saved decision and seed.
3. Compare the result with the forecast. Check whether the best trade carried the result.

The exercise saves a working copy in `private/flight/`. To check the math in code, fill in `net_bp` there and run `python3 private/flight/my_trade.py`. Append `--solution` for the worked example.
