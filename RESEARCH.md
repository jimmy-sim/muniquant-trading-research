# From History to a decision in 60 minutes

This is an offline comparison tool. Only the live simulation earns points.
Use the [operator checklist](OPERATOR.md) for deployment. Jimmy chooses
the rule, handled risks and fallback. Any rule still needs its own tested bot.

## Rehearse now

```sh
python3 -m unittest discover -s tests -v
python3 -m mq.research demo
python3 -m mq.research demo --fresh
python3 -m mq.scoring 2.5 5 --compare 1 8
```

The demo uses generated data, a planted opening move and invented delays.
It runs both stages without writing files. A profitable result here shows
that the tool can recover a planted effect. It says nothing about a new market.
The second demo plants an intraday response one hour after a news item first
becomes eligible. It runs the same rule comparison as the paired timing study.

## Between attempts

Codex owns this review after every attempt, including wins and the final
qualifier. Begin as soon as the round ends, without waiting for Jimmy to
prompt, supply a result or approve routine offline changes. A profitable
run can still hide a poor choice. Prioritize an active timer and resume
unfinished work after the round. Never change a running or frozen bot.

For C09–C14 use `python3 -B -m mq.journal pending` from the project root.
It reads local completion markers only. A terminal event can start the
review even if the platform result is missing. Verify actual exposure
separately. PENDING lists slots to review. SYNC lists reviewed slots still
awaiting a verified push. IDLE means nothing is due. DEFER means a round
appears active or unresolved. DONE means all six reviews and verified
pushes were recorded. Check the current conversation for a timer
before acting because Start can precede the first local file.

1. Compare the frozen forecast and rules with reconstructed cash, hourly
   marks and closes. Mark unreported platform readings as pending. Keep
   estimates separate and reconcile any later report in a dated addendum.
   Inspect missing data, failed
   orders, exposure, latency, costs, drawdown, concentration and time lost.
2. Check the strongest rejected alternative. Isolate signal, timing, size and
   execution by changing one thing at a time. Include a constant one-lot
   comparison for any change in sizing. Label retrospective experiments
   separately. Seek evidence against the proposed fix across earlier windows.
3. Implement worthwhile improvements to reusable research, execution
   checks and tests offline. Compare with the prior version on known or
   synthetic data and run `python3 -B -m unittest discover -s tests -q`.
   Record rejected changes too. Preserve decisions, logs and deployment
   copies. If evidence is weak, keep the existing behavior and say why.
4. Update the private ledger and contribution record. Complete the
   finished slot's `improvements.md` and run `python3 -B -m mq.journal improve c09`
   with that slot. This creates a read-only `improved.md` once. Link to it
   from the next setup. Earlier `reviewed.md` files cover the preceding
   round. Use `python3 -B -m mq.journal new c10` only for an unprepared
   next slot. No successor is needed for the last review.
5. [Commit and push](#private-github-checkpoint) after every completed
   challenge. Repeat the pending check to catch interrupted work. For SYNC
   only, resume the GitHub step without redoing the research.
6. Report material findings and remaining risks briefly. Leave the next
   timer off. Jimmy keeps all live choices, credentials and account actions.

### Private GitHub checkpoint

Jimmy authorized a commit and push after every challenge, including the
last. Keep the research offline. Use GitHub only for the private repository.

1. Update [CHANGELOG.md](CHANGELOG.md) with a short engineering note for
   the slot. If no code change was justified, explain the check and why the
   current behavior was retained. Keep the private debrief on the Mac.
2. Inspect the working tree and the outgoing commits. Stage only reviewed
   project files by path. Exclude unrelated edits, keys, personal links,
   official materials, History, strategies deployed for individual rounds,
   logs, live prices, headlines, account details and private reports.
   Check the staged diff and rerun the offline tests from a clean copy.
3. Commit on `main` with the slot and subject in the message. If retrying,
   locate the existing commit first. Verify that the signed-in GitHub user
   is `jimmy-sim` and the sole origin push URL is
   `https://github.com/jimmy-sim/muniquant-trading-research.git`. Verify
   GitHub repository ID `1509804908`, ownership and private visibility
   before transfer. Push only the reviewed main branch, without force or
   tags. Stop the transfer if the destination, visibility or history
   disagrees. Preserve local work.
4. Confirm the commit on GitHub's private `main`. Save the full verified
   commit SHA alone in `private/<slot>/pushed.sha`. If a push already
   landed, verify its place in the branch history before writing the
   receipt. An unverified transfer stays due for the next check.

## When an attempt starts

1. Read the supplied AI_BOT_GUIDE.md, client and template. Verify the live
   dates, costs, session clock, exposure limits and recovery behavior. Check
   the data format against [history.py](mq/history.py). Review the private
   timing samples. The example below assumes fresh account checks at order
   time and 30-second HTTP keepalive. Replace the paths and horizon as needed.
   The first profile approximates timing for the old daily baseline. The
   paired file models warm and cold connections throughout the new comparison.
   For separately approved fixed-time advance checks use the appropriate
   scheduled sample, such as `private/latency/delays-c01-c02-c03-c05.json`,
   for the daily baseline. The paired study still models fresh reads only.
   Test the actual approved execution mode separately before a decision.
   For the same personal setup as C08, compare frozen candidates under
   the pooled C06–C08 and personal-only C08 timing samples before the final
   historical check. Resolve any switch in preference explicitly. The
   account and transport can differ between attempts.
2. Write a short hypothesis and a result that would change your mind. Run
   the screen from the project directory. Keep all output under private/.
   This reads three CSV files. It never executes files from the History folder.

```sh
python3 -B -m mq.research screen --history private/c09/muniquant_qualifier_history --timing private/latency/fresh-30s-c06-c07-c08.json --fresh-pairs private/latency/fresh-30s-pairs-c06-c07-c08.json --personal-pairs private/latency/fresh-30s-pairs-c08.json --horizon 170 --out private/c09/study
```

3. Read **screen.md**, starting with the fresh checks comparison. The
   separate daily table is a baseline. Check [signal deterioration](#signal-deterioration)
   for the lead, each component and the simpler control. Compare timing, trade count and risk. Record a
   provisional preference, the best alternative and any extra exploration
   before looking at the final block. If the library misses a plausible effect,
   investigate on earlier data only. Record every added screen separately.
   Write down what the last block would have to show to change the choice.
   Include the most credible simpler version even if the library rejects it.
4. Run the next command once. **final.md** keeps the comparison order fixed.
   Treat any further work on these dates as retrospective. A new folder cannot
   make inspected dates unseen again.

```sh
python3 -m mq.research reveal --history private/c09/muniquant_qualifier_history --out private/c09/study
```

5. Use the first table for the discussion. A leader can still lose money.
   Review the strongest objection, feasible lot changes, fallback and intervention
   conditions before Jimmy decides. Record the selected strategy version,
   forecast, scope of the search and reason for rejecting the alternative
   in the existing decision draft. Smoke test the actual callback, then freeze
   it and the forecast. Preserve the last ten minutes for deployment.

### Does news add anything to the weekday?

With `--fresh-pairs`, the [opening test](mq/opening.py) proposes at most one
additional comparison. It cannot change the automatic leader, fallback or
blend. Look for the **same weekday** in each later block. Would always
buying or always selling on those dates have done as well? Check the two
legs separately and subtract the best trade. A small number of dates on
one side can drive the entire result.

Discovery uses early dates only. Cross weekdays with publication window,
category and sign. Contrast one matching item with none. Require pre-open
and prior after-close coverage, skip duplicate matches and check for
missing individual items before considering any live rule. Entry and exit
are each delayed one bar in discovery. Both groups need at least 12 dates
and four per chronological half. Require positive net results on both sides
and the same direction of the difference in both halves.

The diagnostic compares the best stable contrast with the absolute maximum
over all count-eligible contrasts with variation under 999 synchronized
weekly sign flips. Advance only when at most 5% match or exceed the observed
score, including the usual one-count adjustment. This relies on symmetry
and covers only this search. Recheck all five fixed plans at one lot in
validation, then the reserve. No strength or size search is included.

The optional `--personal-pairs` needs `--fresh-pairs`. It replays the frozen
shortlist with the same random draws and only personal API delay samples.
Review profit sign changes and Sharpe ordering reversals against the lead.
The pooled sample includes the personal observations, so the two runs share
evidence. Both profiles stay fixed through the reserve.

### Does an optional filter help?

Use [filters.compare](mq/filters.py) on custom rules with isolated round
trips. Both plans must use the same safety checks, allowed inputs, entry
and exit times and sizing on common trades. The filter may skip entire
trades. For reversals, resizes and different exits, use the regular paired
replay instead. Never drop malformed-data or account checks as an experiment.

Before inspecting the last dates, name the unfiltered control and decide
what would justify removing trades. Run the check on each later block.
The two plans share random timing draws. It measures the net losses avoided
on the original schedule, then the separate effect of new delays caused by
longer gaps between orders. A positive figure favors filtering. Subtract
the largest loss avoided to test dependence on a single event. The medians
of the separate effects need not sum to the median total. Review the paired
Sharpe change and the point scenarios, especially if activity drops below
eight. Mixed evidence favors keeping the simpler control in the comparison.
These diagnostics do not change the automatic ranking or choose a cutoff.

```python
from mq import fills, filters
draws = fills.draws(170, 101, seed=8241 + start)
check = filters.compare(prices, unfiltered_plan, filtered_plan, profile, draws)
```

Use prices at the initial open and each close, and 1-based target changes
as in [fills.schedule](mq/fills.py). Identical plans return None.
See [tests](tests/test_filters.py) for runnable examples.

### Fresh checks across strategy types

This section applies to `--fresh-pairs`. The original daily ranking and
its control tables remain available below it. The fresh comparison is an
independent opinion on the same data. A validation leader is a research
candidate. A weak result warrants targeted work within the same time budget.

1. **Discovery.** [Selection](mq/selection.py) replays the daily candidates,
   fixed intraday reactions and available delayed-news controls on disjoint
   early windows at one bar of delay. To find events beyond the fixed topics,
   try both signs, both directions, 09–10, 11–14, 15–19 or 09–19 first
   eligibility, and two or three bars. Nine categories imply 288 additional
   trials, many correlated. Only the first qualifying item of each day
   counts. A signal renews a still-open hold without adding size. Day one
   stays flat for event trades. Both holds need room for three bars before
   the reserve. For example, `event/OTHER/-1/11-14/-1/3h` shorts one lot
   on negative OTHER news first eligible at 11–14 and exits three bars
   after that decision. `reaction/-1/48/3h` uses the separate fixed topic
   group and a rise over 48 hours. The after-close rules use the exact
   topic and direction in `fresh.specs` in screen.json.
2. **Limit the search.** Require positive net in at least two thirds of
   discovery windows, positive total historical net and median four closes.
   Rank by median then mean hypothetical points and positive windows.
   Keep at most two event topics with both exits. Propose at most one
   new equal-lot combination of the strongest one-lot rule and the first
   other qualifying family with absolute net return correlation at most
   0.4. Net both targets before booking one order on the shared account.
   Existing daily blends are diagnostics. Every component needs its own test.
3. **Fill assumptions.** [Fills](mq/fills.py) uses the previous observed
   confirmation to compute idle time at each new order. The first and
   ≥30-second gaps use the cold sample. Use the other bucket for shorter
   gaps. Draw quote lag together with confirmation time. Block the next
   action through confirmation, round additional waiting to the nearest
   half-second tick and require distinct fill ticks. Flag infeasible paths
   instead of dropping individual draws. This approximates serial processing.
   A connection can expire earlier. The combined sample has just 13
   first or long-idle orders. Five belong to the personal access sample.
   Timing affects exposure and cost. The signal and intended exit stay fixed.
   The 31 draws share random numbers by decision tick. Include flat hours
   after the first tick and observe equity before fills. That convention
   matched all nine displays through C08 including practice. Official
   sampling remains unconfirmed. Test 0–3 fixed bars and replay the same
   draws at double spread. See History AI_BOT_GUIDE.md §§1–5 and the
   qualifier guide p. 3 for the documented market and scoring rules.
   For every rule above one lot, compare the full target to the same signal
   capped at one lot. On each fill use the same quote for the capped portion
   and the additional lots. Their signed changes add exactly, including on
   reversals. Report extra profit after spread and without its single best
   continuous trade. Also let the cap change the order queue and recompute
   its Sharpe with common timing draws. Review the median and p10 paired
   differences. Prefer a one-lot cap if either the median incremental Sharpe
   or the median extra profit excluding the best extra trade is nonpositive
   in a recent block. Record any exception before launch. This is a risk
   diagnostic and leaves the research ranking fixed. Apply
   `fills.sizing_check` to discretionary rules as well. Several trades on
   one date may share the same underlying risk.
4. **Validation.** Require the early support above and positive net after
   removing the best trade on the median timing path in both later windows.
   Both timing p10 Sharpes must be positive. Prefer the higher worst-window
   average of median points across the three illustrative fields. Break ties
   by average points, higher minimum timing p10, then fewer orders. A proposed
   pair must also beat each leg and the strongest standalone in both
   windows by Sharpe and in minimum scenario points. Require it to win at
   least 75% of defined paired five-session resamples with at least 95%
   defined. Resample aligned hourly return blocks within windows, choosing
   a common timing draw per window. This tests the realized comparison on
   fixed rules. It cannot validate the search or predict the next regime.
5. **Check for luck.** Sum each candidate's net hourly returns in five-day
   groups and average across timings. Standardize the sum by the square
   root of the sum of squared group totals. Jointly flip each group's sign
   across all active validation candidates 999 times. Compare the lead's
   observed statistic with its own flipped values and the best flipped
   statistic across plans. A large latter fraction means an apparent
   winner was easy to obtain under this artificial null. The diagnostic
   assumes symmetric blocks and conditions on prior discovery. It misses
   manual searches, regime changes and dependence across blocks.
6. **Freeze and challenge.** Show the lead, a supported alternative from
   another family, the daily reference and applicable same-signal controls.
   Repeat with 101 paired draws and a separate seed on the frozen set only.
   If timing changes the order, treat the gap as unresolved. Compare activity,
   costs, last-block losses, concentration and the simpler exit. Require
   an explicit case for adding a second leg or increasing lots. The reserve
   never changes the stored ranking. Record any human override and why.

### Comparing the lead with a higher average

The default fresh-check choice prioritizes the weaker validation block.
Before revealing the final block, also compare the strongest average
after-cost Sharpe across those same two windows. Consider only previously
supported standalone rules with at least eight closes in each window.
Rules above one lot also need incremental sizing support in both. Add at
most one such challenger plus its usual controls, only if it beats the lead
on average. A fallback may also be the challenger. The lead and fallback
stay fixed. A strategy with fewer closes can still win the original ranking.

The report compares the lead with the challenger and fallback. Positive
gaps favor the lead. Use the point gap from each pair of intact timing
draws before taking the median. Compare all three hypothetical fields.
Once both rules reach eight closes, more closes earn no extra multiplier.
A higher Sharpe can still tie at a scoring limit. Seven closes cap the score
at 87.5 and five at 62.5. Include the actual trade multiplier when
comparing a rare signal. Never add an unsupported trade just to hit eight.

The p10 to p90 Sharpe gap uses 501 resamples of aligned five-day groups
within one window, varying the shared timing draw as well. It is conditional
on the rules and history already selected. A range spanning zero means
the ordering is sensitive to which dates repeat. Record what warrants
choosing the alternative over a more consistent rule before the final check.
For a custom pair, use `selection.paired_review(lead_runs, other_runs, seed)`
on the two lists returned by `fills.evaluate` for the same dates and draw
matrix. Retain missing comparisons as unknown.

### Signal deterioration

[The diagnostic](mq/stability.py) runs after selection. The screen compares
the second validation block with the first. The reveal uses both validation
blocks pooled by active date as the reference for the reserved block. Prior
windows are reused from the saved screen. Check both reports. A rebound in
the last block may follow a weak validation period.

- Collapse the net position to its sign so changing size cannot disguise a
  weak prediction. Measure the sum of signed price moves per exposed date
  in basis points of that date's opening mark. Each date counts once.
  Deduct spread on both sides. Shift both entry and exit one bar in a
  separate stress, keeping the same dates and denominators. These figures
  measure direction. Use the full replay for account return and Sharpe.
- Compare a positive gross mean with the next mean. Flag sign loss or a
  fall of at least half. Also flag loss of a positive net or delayed edge,
  shrinking activity and a reversal of gross or net sign within the latest
  block. Require ten exposed dates across five occupied five-date groups
  on each side for directional comparisons. Sparse evidence stays unresolved.
- The p10 to p90 range describes 501 seeded resamples of five-date groups
  within each window. It does not adjust for trying many signals. Check the
  original size too. A timing warning means immediate net gain was less
  than half the positive gain on the simulated median-Sharpe path.
- On a warning compare the frozen alternative and the simplest feasible
  version, including one lot. Explain what still supports any extra risk or
  complexity. If the alternative has the same weakness, say so. Warnings
  never change the ranking, start a trade or reverse a signal.

For a custom plan, run the same check on each leg and the net position.
Use local quote indices from `fills.changes`, close before the last
date and give `start` as the zero-based index in the complete history.
Omit `simulated_pct` when a compatible replay is unavailable.

```python
from mq import stability
from mq.backtest import marks

def measure(days, start, horizon, plan, simulated_pct=None):
    prices = marks(days[start:start + horizon])
    return stability.window(prices, plan, start, simulated_pct=simulated_pct)

# Save the first two measurements and comparison before opening the reserve.
validation = stability.review([v1, v2])
# After the one reveal, append the predeclared rule's reserved measurement.
confirmation = stability.review([v1, v2, reserved])
```

### Original daily screen and additional controls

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
