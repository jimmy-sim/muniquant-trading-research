# From History to a decision in 60 minutes

This is an offline comparison tool. Only the live simulation earns points.
Use the [operator checklist](OPERATOR.md) for deployment. Jimmy chooses
the rule, handled risks and fallback. Any rule still needs its own tested bot.

## Rehearse now

```sh
python3 -m unittest discover -s tests -v
python3 -m mq.research demo
python3 -m mq.scoring 2.5 5 --compare 1 8
```

The demo uses generated data, a planted opening move and invented delays.
It runs both stages without writing files. A profitable result here shows
that the tool can recover a planted effect. It says nothing about a new market.

## Between attempts

Codex owns this review after every attempt, before recommending another
Start. Begin it without waiting for Jimmy to ask. A profitable run can still
hide a poor choice. If a timer is running, prioritize that attempt and
record unfinished checks separately. The review never blocks a live launch.

1. Compare the frozen forecast and rules with the reported platform result,
   reconstructed cash, hourly marks and closes. Inspect missing data, failed
   orders, exposure, latency, costs, drawdown, concentration and time lost.
2. Check the strongest rejected alternative. Isolate signal, timing, size and
   execution by changing one thing at a time. Include a constant one-lot
   comparison for any change in sizing. Label retrospective experiments
   separately. Seek evidence against the proposed fix across earlier windows.
3. Make and test changes likely to affect the next decision. Rehearse on
   known or invented data. Preserve previous decisions, original logs and
   deployment copies. Explain what stayed unchanged and why.
4. Create the next private draft once with `python3 -B -m mq.journal new c07`
   using the correct slot. Codex fills `review.md` and saves the timestamped
   record with `python3 -B -m mq.journal review c07`. Report material findings,
   unresolved risks and the next decision briefly. Recheck state after a
   break. Jimmy controls the actual strategy and activation.

## When an attempt starts

1. Read the supplied AI_BOT_GUIDE.md, client and template. Verify the live
   dates, costs, session clock, exposure limits and recovery behavior. Check
   the data format against [history.py](mq/history.py). Review the private
   opening and scheduled delay samples. Use an alternative profile for fresh
   reads or different infrastructure. Replace the paths and horizon as needed.
   The example below assumes approved fixed-time advance reads. For
   fresh checks with a 30-second idle timeout, substitute
   `private/latency/fresh-30s-c06.json` as a sensitivity case. Its opening
   sample represents long idle times and its other sample represents shorter
   intervals. Model later long gaps separately and test both one and two
   bars of delay. Do not treat the scheduled profile as evidence about fresh
   checks or assume permission to use early reads.
2. Write a short hypothesis and a result that would change your mind. Run
   the screen from the project directory. Keep all output under private/.
   This reads three CSV files. It never executes files from the History folder.

```sh
python3 -m mq.research screen --history private/c07/muniquant_qualifier_history --timing private/latency/delays-c01-c02-c03-c05.json --horizon 170 --out private/c07/study
```

3. Read **screen.md**. Compare timing, trade count and risk. Record a
   provisional preference, the best alternative and any extra exploration
   before looking at the final block. If the library misses a plausible effect,
   investigate on earlier data only. Record every added screen separately.
4. Run the next command once. **final.md** keeps the comparison order fixed.
   Treat any further work on these dates as retrospective. A new folder cannot
   make inspected dates unseen again.

```sh
python3 -m mq.research reveal --history private/c07/muniquant_qualifier_history --out private/c07/study
```

5. Use the first table for the discussion. A leader can still lose money.
   Review the strongest objection, feasible lot changes, fallback and intervention
   conditions before Jimmy decides. Record the selected strategy version,
   forecast, scope of the search and reason for rejecting the alternative
   in the existing decision draft. Smoke test the actual callback, then freeze
   it and the forecast. Preserve the last ten minutes for deployment.

### What the reports measure

- **Clock and accounting.** History guide §§2–4 and the supplied qualifier guide
  p. 3 govern the model. The loader checks weekday continuity, 12 hourly
  bars, prices, daily OHLC and volume, unique news IDs and first eligibility.
  It excludes news first tradable after the sample. A complete-looking file
  cannot prove no events are absent. Check the live batch separately.
  Targets for 08:00 use completed prior days and eligible opening news.
  A noon signal uses intraday news tradable by 12:00 and exits at close.
  No signal can earn the first live hour. Prior price history may warm up
  features. Each block starts flat and treats its first signal as a fresh
  episode. The last day is reserved for delayed closing. [Backtest](mq/backtest.py)
  marks all hours, including flat periods, at the close. A fill incurs cost
  on that mark and earns the following move. It uses 25 tonnes per lot,
  2.5 bp per side, $1 million start, signed integer lots, a five-lot order cap,
  a 20-lot position cap and a conservative capital check for new risk.
  Resizing in the same direction keeps the trade open. A reversal splits
  the cost between the exit and new entry. A close requires a full bar held.
- **Equity timing.** For each finalist, replay its median-Sharpe timing draw
  with marks before and after a fill. The before-fill convention first shows
  the cost in the next return. Also compare starting at the first mark, which
  omits the initial return. These diagnostics preserve every order. Ranking
  still uses the full series with after-fill marks. Also record before-fill
  equity from the first tick. Of the four conventions, this has matched
  the most displayed results. The actual sampling convention is unconfirmed.
- **Intraday comparisons.** Six fixed [event checks](mq/intraday.py) run
  alongside the daily competition. Test the same three topics in both
  directions. Sell on negative news after a rise or buy on positive news
  after a fall, comparing the last closed price with 36 or 48 trading hours
  earlier. Keep the corresponding unfiltered control. Only intraday items
  first eligible at 09–19 can trigger. Skip day one, renew the three-bar
  exit on a fresh matching batch, never add a lot and reserve the last day.
  Compare two and three bars on the same trigger set, for twelve trials.
  Renewals at expiry extend the position. An event just after the earlier
  expiry can cause a second entry, so watch costs and completed trades.
  The report flags changes in the better duration when fills are delayed.
  For a custom event family use `exit_comparison(prices, slots, side)`.
  Slot k is the first executable index in a series including the opening
  mark at zero. Leave room for a three-bar hold plus three bars of delay.
  These checks are additional trials. Their unranked results on the two
  validation blocks and one reserved block use immediate fills and one- to
  three-bar delay stresses. Test a candidate across discovery periods and
  model irregular execution separately before choosing it. Keep the
  fixed-time delay sample separate. Exclude repeated prices from estimates
  of delay frequency, then test possible assignments for equity sampling.
- **Discovery.** The last three full blocks are reserved. At least two earlier
  blocks and 20 warmup dates are required. Discovery uses all earlier full
  blocks after warmup, separately reset, with immediate fills. The top nine
  opening categories are chosen by discovery frequency. [Signals](mq/signals.py)
  include three-day runs, 20-day mean deviation, three-day direction, weekdays,
  month ends and starts, opening and morning news, and a pre-open weekday
  interaction for the most common opening category. A practice-inspired check
  requires an observed positive or negative pre-open event in one of the top
  three categories on calendar days 1–5 or 26 onward. Both directions are
  tested. Many variants overlap.
- **Month boundaries.** For a separate two-sided comparison, pick one of
  those three categories by the larger count on its less frequent side
  in discovery. Count dates with one negative pre-open item versus dates
  with none. Require both groups and break ties alphabetically. Each usable
  opening requires four or more eligible items with known signs, at least
  one pre-open item, and no repeated negative pre-open item for this category.
  A zero strength can still carry an explicit sign. Skip the first day.
  Compare long on a negative and short otherwise with a matched rule that
  shorts only on an explicit positive when no negative is present. Discovery
  also tests their inverses. Keep the same winning orientation for both rules
  in validation. Keep the active counterpart for the final check if either
  qualifies. A missing article may still invert the direction. Review
  coverage, exit timing and sensitivity to a lost article before deployment.
  Neither rule enters the blend, fixed hold or resizing tests by default.
- **Delayed news.** Separately [test the same after-close batches](mq/news_timing.py)
  at first eligibility and one day later. Use Monday through Wednesday
  publications, skip any source outside the block and keep a full day
  for the exit. The discovery scan checks each topic and sign once at
  strength ≥0.60. A valid batch needs five opening items, both release
  windows and at most one hit. Require at least half the possible dates
  usable, 12 hit and 12 no-hit dates overall and four of each per half.
  Keep at most one pattern with a consistent direction, stronger absolute
  correlation with next-day returns than with immediate returns and
  |correlation| × √n ≥ 3. This is an exploratory filter. Dependence,
  selection and multiple testing rule out interpreting it as a p-value.
  Lock the largest qualifying contrast by this score. Compare the two
  clocks with two lots on a hit and one otherwise, then equal size,
  hit-only and absence-only at the delay. Report separately from the
  daily ranking. A market with sparse news may yield no test. Treat the
  missing-item risk and relevance of the threshold as open questions.
- **Opening pairs.** Count distinct discovery dates with exactly one
  nonzero opening vote in each of two categories. Use pre-open and
  after-close events eligible at the open. Duplicate or conflicting votes
  cannot trigger a pair trade. Select one pair by frequency of agreement,
  breaking ties alphabetically. Compare following and fading agreement on
  discovery only. The selected direction starts each block with day one flat.
- **Position size.** For the top ordinary daily signal and the selected pair,
  compare one lot throughout the signal, morning only, afternoon only and
  one lot rising to two at 14:00. At most one intraday decision per date.
  Keep a feasible, active one-lot control in the final comparison whenever a
  timed variant qualifies. Check the trade multiplier, turnover and losses
  from a one-bar delay. Favor constant size if extra exposure adds dollars
  without consistent improvement in risk-adjusted results.
- **Validation.** Compare two leaders per family, two reference rules and
  a fixed 2-to-1 blend. For the two best active daily candidates and the streak
  reference, compare following the signal, fixed one or two days per episode,
  a two-day maximum, long only and short only. Fixed holds ignore intervening
  changes until expiry. A timed-out episode needs a reset or sign change.
  The first eight positive-median daily rules are eligible for an additional
  equal-weight pair. Pair the leader with the first other rule whose absolute
  correlation of net hourly returns is at most 0.60. This is a screening
  choice. Low correlation alone gives no guarantee of improvement.
- **Timing.** A JSON file contains two lists of 0–3 bar delays, for example
  `{"opening":[1],"scheduled":[0,0,1]}`. The first live tick uses the opening
  sample. Other scheduled decisions draw from the scheduled sample. Each of
  31 seeded draws shares the same timing at each opportunity across candidates.
  The report shows the median-Sharpe path and separate 10th and 90th order
  percentiles. These vary timing on fixed prices and assume independent delays.
  Stress columns use fixed delays of 0, 1, 2 or 3 bars. Doubled cost uses
  immediate fills. No retries, disconnects, missing batches, partial fills,
  forced liquidations or automatic order splitting are simulated.
  After the run, compare gaps between logged ticks with the inferred fill
  lags. The 750 ms split in the private diagnostic is exploratory. Do not
  skip trades or delay exits based on that split. On an expired advance
  check, record its original duration, age and lead separately from the
  replacement. Only the fresh account fields may authorize an order.
- **Selection.** Compute capped full-session net hourly Sharpe with sample
  standard deviation. Apply the trade multiplier in each hypothetical field.
  Take median points per field, then their equal-weight average. Sort by the
  lowest block average, then median average, worst Sharpe and fewer orders.
  This conservative ordering is a local choice. No field probabilities or
  rank forecasts are implied. The first two distinct validation plans and
  the original reversal as a control, when distinct and feasible, advance.
  The review shows losses by side, delay and spread sensitivity, concentration,
  trade count, worst drawdown and exposure. Zero-trade windows receive zero
  points and display undefined Sharpe. Check whether a different field flips
  the choice with `python3 -m mq.scoring` and a repeated `--field LOW HIGH`.
- **Audit.** The screen hashes and checks all input files for integrity but
  drops the final block before building signals or ranking rules. It saves
  source and data digests, config, full variant list, failures, correlations,
  window statistics, a UTC time and the shortlist in screen.json. The reveal
  checks these digests, computes only the frozen comparisons and saves
  final.json. Files are exclusive-create and read-only. Local digests catch
  accidental drift. They provide no independent attestation.

The screen is a starting point for a new market. It can miss effects at
other hours, regimes, category combinations or horizons. Count every manual
variant as well. Timing draws, overlapping signals and successive dates are
dependent evidence. Keep live results from every attempt separate from both
historical tests and the official best-eleven tally.
