# How I compare strategies

I start with a question I can test. After a positive headline, does the price keep rising for an hour after my first possible fill? I write down the entry, exit and result that would make me drop the idea.

## When an attempt starts

I check the new History files against the round’s guide. [The loader](mq/history.py) reconciles daily and hourly bars, checks the trading calendar and assigns each headline to its first eligible bar. For a decision at the open, I can use yesterday’s close and news available at the open. Today’s closing price is still unknown.

I split the data in time order. Each later block has the same length as the live round.

| Period | What I use it for |
| --- | --- |
| Early history | Try price, calendar and news rules. Pick the direction and timing. |
| Next two blocks | Compare costs, Sharpe and completed trades. Choose a shortlist and a fallback. |
| Last block | Check the frozen rules once. Record any change to my decision. |
| Live simulation | Compare fills and results with my forecast. Only this period earns points. |

[`screen`](mq/research.py) saves the shortlist and hashes of the data and research code. `reveal` checks those hashes and keeps the order fixed. If I use the last block to change a rule, I count it as part of selection.

## What I test

| Question | Comparison |
| --- | --- |
| How much can the move shrink? | At my planned size and decision quotes, [compare gross profit with spread](mq/attribution.py). If I earn $100 before $70 of spread, a 30% smaller move wipes out my profit. I check this in each block before counting any gain from better fills. |
| Does the news matter? | [Trade the same weekday](mq/opening.py) long or short regardless of the news. Check days with and without a matching headline separately. |
| How long does the move last? | Compare [two and three bars](mq/intraday.py) on the same triggers, or [trade the same news a day later](mq/news_timing.py). |
| Does a filter help? | [Replay the skipped trades](mq/filters.py) and remove the largest loss the filter avoided. |
| Is the extra size worth it? | [Cap the position at one lot](mq/fills.py). Compare at identical fills, then let the smaller position change the order schedule. |

A missing headline can reverse a signal based on silence. I skip the news signal when a batch fails validation. I also [change one scheduled decision at a time](mq/signal_stress.py) to see how much a missed or false signal could cost. I keep repeated targets in the schedule so a missed entry can still happen at the next decision. If later decisions depend on the position, I rerun the strategy instead.

### Fresh checks across strategy types

For orders that require a fresh account read, I sample fill delay and confirmation time together. The first order and orders after at least 30 seconds idle use a separate sample. I use the same random draws across rules, then try fixed delays of zero to three bars and double the spread.

The [simulator](mq/backtest.py) starts with $1 million, uses 25 tonnes per lot and charges 2.5 basis points per side. I check those assumptions against the supplied bot guide (§§2–4) each round. I reserve the last day for delayed exits.

### Does my choice depend on the session?

I [replay the shortlist](mq/shortlist.py) with each comparable session’s delays separately. For each pair I take the median Sharpe difference across matched draws. If its sign changes between sessions, I treat the ranking as uncertain. When the evidence is close, I favor the simpler rule that still has enough trades.

I also check [one opening signal](mq/explicit.py) that trades only on an eligible headline. I compare hit and non-hit dates within each weekday, require positive net moves in both halves of early history and test the strongest result against weekly sign flips across the search. It stays a comparison unless it survives both validation blocks under every timing sample.

When a weekday signal qualifies, I also freeze the strongest stable signal from a different news category. I use the early dates only. For a score of `s` and `m` eligible contrasts, I require `2m exp(−s²/2) ≤ 0.05`. This bounds the chance of a score that large anywhere in that search under independent weekly sign flips. It assumes sign symmetry and covers only this family of tests.

I replay that alternative at one lot. I skip incomplete batches and duplicate hits. In both validation blocks under every timing sample, each side must earn its costs and the combined rule must pass the usual checks and beat always buying and always shorting the same weekday on Sharpe. I keep the original ranking and review the comparison separately.

### Comparing the lead with a higher average

I prefer a rule that holds up in its weaker validation block. The [ranking](mq/selection.py) averages estimated points across three hypothetical fields in each block, then compares the lower of those two averages. I also check the strongest qualifying standalone rule by average Sharpe. If small changes in timing reverse the order, I treat the gap as unresolved.

### Signal deterioration

I look at each side separately. [The check](mq/stability.py) reduces positions to one lot and compares the signed move per active day across blocks. A drop of half or a change in sign makes me revisit the simpler rule. With fewer than ten active days or five occupied five-day groups on either side, the evidence is thin.

At planned size I also resample five-day groups of dollar P&L with replacement, including idle days. I count how many of 1,001 draws lose money over the same horizon. This tells me how much I relied on a few good weeks. It cannot predict my chance of losing the next round.

### How much did the search help?

I include every custom variant I tried in [`review_custom`](mq/research.py), including the losers. I flip the signs of five-day returns 999 times, using the same signs for every rule. I count how often my rule matches or beats its original standardized result and how often any tested rule does. A large gap warns me that trying many rules may explain a strong result. This assumes sign symmetry and only covers the plans I supplied.

I check whether profits depend on five strong days. My [original test](mq/robustness.py) splits the block into weeks. A run from day 4 to day 8 can look like two separate wins, so I now check [every five-day stretch](mq/concentration.py). I look at the 10th percentile of the remaining profit across timing draws. Separately, I count completed trades outside the busiest stretch.

For two different signals, I test a combined position of at most one lot. Opposing signals cancel. I replay the resulting orders and costs, then compare against each leg on the same dates and delays. I look for a positive Sharpe gap even at the 10th percentile of paired resamples, with no drop in estimated points in any scenario.

### Did the extra trades help?

Before the last block I list the [simpler versions](mq/incremental.py) I would actually trade. I replay each separately because removing an order can change the next fill. I subtract each simpler rule’s weekly profit from the full rule’s, then remove the best week for that difference.

I revisit a simpler rule if it clears eight trades, beats the full rule on Sharpe in every sampled delay and at all four fixed delays, and matches or beats the median paired points in every field scenario with at least one win. I check whether the lead changes when I resample weeks. Timing draws reuse the same market path.

For each of the 166 possible five-day stretches in a 170-day block, I omit the same dates from both hourly return series. I take the median Sharpe difference across matched delays. If one omission erases the lead in either validation block, I favor the simpler rule when both meet the activity requirement. The orders stay fixed. This measures dependence on a few dates.

I tested this on earlier rounds with 101 matched timing draws. In round 10’s second validation block, the median Sharpe advantage from adding the calendar signal was 0.37. Omitting one stretch turned that into a 0.45 deficit. In round 11, doubling the short side kept an advantage of at least 0.15 in both validation blocks across all omissions.

## Why I count completed trades

The qualifier uses annualized Sharpe from net hourly equity returns, including flat hours. A completed trade must open, stay open for at least one bar and close. If I complete five trades, I earn only 5/8 of the points. The multiplier reaches 1 at eight trades.

```sh
python3 -m mq.scoring 2.5 5 --compare 1 8 --field -2 3 --field -1 3
```

| Hypothetical field bounds | Sharpe 2.5, five trades | Sharpe 1.0, eight trades |
| --- | ---: | ---: |
| −2 to 3 | 56.31 | 60.40 |
| −1 to 3 | 54.77 | 50.50 |

Moving just the lower bound changes which rule wins. I use these scenarios to compare choices while the field is unknown. The [scorer](mq/scoring.py) implements page 3 of the qualifier guide. The best 11 of 14 scores count.

Once I have eleven scores, a new 70 helps by 10 points if my 11th score is 60. I [calculate that improvement](mq/cutoff.py) for each timing draw before averaging over the two validation blocks. I keep field assumptions separate and try hypothetical cutoffs of 40, 60 and 80. I reassess after each attempt because the cutoff can move. Equal points can still affect the return tiebreak.

I also [move the start date](mq/boundaries.py) through both validation blocks. When I replayed round 13, the price rule closed 10 and 9 trades in the two blocks but only 7 in one shifted window. The combined rule closed at least 9 in every window. I use the 171 overlapping starts to spot fragile choices and keep the two original blocks for the validation average.

## What if a reversal expires?

Going from short one lot to long one normally takes a single two-lot buy. In round 12 my check ran past the two-second entry limit. Blocking that buy left the short open.

With exclusive control I can enable `flatten_on_expiry` in the [execution module](mq/execution.py). If the signal expires before submission, I discard it. If I have a position, I check the account again and send only the quantity needed to get flat. I check the fill and position, reset the strategy on the feed gap and skip queued ticks before considering another signal.

I tested the [same delay in both directions](tests/test_execution.py). A failed second check stops the runner. A confirmed refusal of an exit allows one retry. An uncertain order result never triggers another order.

## Between attempts

I compare the [forecast](mq/journal.py) with actual fills, fees, position sizes and hourly equity. I separate changes in trade count, dollars traded per close, gross move, spread and fill prices. When I have the inputs, I replay the strongest alternative on the same dates. I keep those estimates separate from the platform result and record every round, including the three that may drop out of the standings.

## What if a fill falls outside the model?

My original delay samples covered zero to three bars. In the last round, two fills matched quotes four bars later. I kept the original forecast and added a [paired replay](mq/delay_audit.py) for completed rounds. I run the same draws twice, first with each measured delay and then with delays capped at three bars. I preserve the time to confirm each order in both runs. A unique quote match gives an estimated fill time. I count ambiguous matches separately.

I can reproduce the comparison on [artificial fills](tests/test_delay_audit.py) with `python3 -m unittest discover -s tests -p test_delay_audit.py`.
