# Trading Strategy Research and Execution for the Munich Quant Championship

**Private · offline by default.** Can a rule selected in 60 minutes survive
costs and execution constraints on an unseen path? The first decision is which
apparent effects are still tradable by the time an order can fill. Jimmy owns
the selection and deployment. Codex wrote the research tools, execution module
and tests. Organizer files, private evidence and launchers stay outside Git.

## Start here

From this directory, use Python 3.10+ with the standard library. No install,
network, keys or platform actions. Tested locally with Python 3.13.

```sh
python3 -m unittest discover -s tests -v
python3 -m mq.rehearse
python3 -m mq.research demo
python3 -m mq.research demo --fresh
```

The last command plants a response one hour after an intraday release.
It compares daily decisions with event triggers and reports how waiting
for account confirmation changes the simulated result. This uses invented
data and timing. The [fresh-check study](RESEARCH.md#fresh-checks-across-strategy-types)
explains how to compare candidates and keep the last block out of selection.

See the [operator checklist](OPERATOR.md) and [engineering log](CHANGELOG.md).
The working Mac keeps the schedule, ledger, debriefs and execution evidence
under `private/`. The tests and synthetic demos run without those files.

After every round, Codex independently [reviews the evidence](RESEARCH.md#between-attempts),
implements useful offline fixes and verifies them before recommending another
Start. A successful run still needs a review. Jimmy chooses the live rule and
controls Start, credentials, activation and any emergency close.

For a new round, follow [the research procedure](RESEARCH.md). The new
replay checks all hourly bars, compares delayed fills, records a shortlist
and withholds performance on the last block until a separate command.
The [signal review](RESEARCH.md#signal-deterioration) compares one-lot
direction, costs and a one-bar delay across consecutive windows. Read
the warnings for each leg before choosing a combination.
For larger positions the [sizing check](mq/fills.py) measures the extra
profit at identical quotes, then replays the one-lot cap on its own order
schedule. Review dependence on the best stretch of added exposure.
The original small example below remains a hand-check of accounting.
Local evidence notes in `private/EVIDENCE.md` track who did what.

## Scheduled execution

Use [the execution module](mq/execution.py) with one reviewed client and one
operator. For a known decision hour, start one account read four bars ahead.
Only the actual decision tick supplies the signal. The default early read
is bound to one step and bar. Each check expires three seconds from request
or two from response, whichever comes first. These are local limits.
An unchanged target sends nothing. The module has no launcher.

For a reviewed daily strategy, pass the client's `Rejected` class and the
verified session dates. Supply a private recorder, a short strategy version
and a callback `decide(tick, lots)` returning a signed lot target or `None`
plus a reason code. The following example assumes the decision tick is 19:00.
The eligibility function may use the known calendar and current confirmed lots.

```python
from mq.execution import Execution, at_hour

session = Execution(client, record, rejected=Rejected, first=first, last=last,
                    lot_cap=1, version=version, solo=True)
session.run(decide, plan=at_hour(19, eligible=eligible))
```

For irregular intraday events, an explicitly approved `rolling=True` session
with `solo=True` can start a read covering the next one to four consecutive
bars. A plan returning four covers four steps, including a weekday rollover.
Only one order can consume it. An adjacent order takes a fresh reading.
Use this only with a validated weekday calendar and an interruption policy
that resets the signal. Compare the [intraday controls](mq/intraday.py)
and test actual client timing before choosing this mode.

Omit the plan and leave `solo=False` when sole control cannot be verified.
Verify bot and team positions still agree. Never combine early reads
with manual orders, other bots or resting instructions. A stop leaves any
open position in place. Confirm actual lots separately.

After checking the supplied client, run its integration test with in-memory
HTTP and feed transports. The optional benchmark uses fixed synthetic delays.

```sh
PYTHONPATH=private/practice/approved-v1 private/practice/.venv/bin/python -B -m mq.client_check --benchmark
private/practice/.venv/bin/python -B private/latency/verify.py
```

The first command requires a local copy of the reviewed client and its
dependencies. The second also needs the private evidence. The practice
AI_BOT_GUIDE.md covers limits in §3, timing in §4 and client and team
behavior in §§5–6. Check those sections and the new template and client
again for each challenge. A mock measures local dispatch, with no inference
about future fill prices, exchange latency or score.

## Flight exercise

[Offline worksheet](FLIGHT.txt) · Run `python3 -m mq.flight` or double-click
`Flight.command` in Finder. The first run prepares an original 120-event
history and a coding exercise in `private/flight`. Edit your copy there.
The simulator uses its own implementation. The frozen decision records the
seed for ten new days. Menu 4 repeats that path. This is separate from the
qualifier ledger and never touches the official account or practice slot.
The two field ranges are illustrative. The sample generator is designed for
teaching, with deliberately calibrated historical means.

## What the onboarding video adds

- **Research overview.** The organizers deliberately embed effects in the
  synthetic market and permit AI help with analysis and implementation.
  Spend the first research pass testing a specific effect after costs. Jimmy
  chooses the strategy and parameters.
- **Challenge selection.** Unlocked challenges can be played in any order.
  The schedule uses release order for convenience.
- **History walkthrough.** Expect hourly prices, daily prices and timestamped
  news. Inspect the actual files for each challenge. The video points to
  `AI_BOT_GUIDE.md` for field definitions, order timing, fees, sizing, trading
  limits and launch instructions. It gives no specific fill delay or fee rate.
- **Bot and account walkthrough.** Creating a bot registers it. Its code runs
  on the Mac. Check green and Active separately. Use My account for equity and
  position and History for fills. Use the PDF's full trade definition (p. 3).

**First timing check, our research rule.** Match features by when the bot could
know them. A daily row stamped with today's date may include a closing price
still in the future at an hourly decision. Use the last confirmed completed
daily bar until the guide establishes what is visible. For news, distinguish
publication, first observation, first possible fill and exit. Measure the
return from the executable entry. Flag ambiguous same-timestamp events and
stress one bar later. Treat unavailable timing information as unknown.

## What the rehearsal proves

[mq/replay.py](mq/replay.py) owns the five synthetic marks and a toy sign rule.
An hour is a simulated bar. Mark prior holdings, execute the instruction from
one bar ago, charge costs, then observe this hour's news sign and decide.
Positive targets request long, zero flat, negative short. Repeated signs hold.

| Hour | Seen at decision | Assumed fill at this close | Gross change | Cost | End equity |
|---|---|---|---:|---:|---:|
| 0 | 100, positive → long | none | 0 | 0 | 1000.00 |
| 1 | 110, neutral → exit | buy 1 | 0 | 1.10 | 998.90 |
| 2 | 112, neutral → flat | sell 1 | +2 | 1.12 | 999.78 |
| 3–4 | 109, neutral → flat | none | 0 each | 0 | 999.78 |

At entry, floor(20% × 1000 / 110) gives one lot. No position earned the
100 → 110 move. Two fills make one completed trade. At an invented 100 bp per
side the net is −0.22. Delaying both fills one more bar gives 109 − 112 −
1.12 − 1.09 = −5.21. There are only four returns. This is an accounting test.

**Local assumptions.** Config sets delay (at least one bar), equity, exposure,
lot size, cap and cost. Full fills at the reference close, sizing at fill time,
a linear fee, no spread beyond it and no forced terminal liquidation are
provisional. No flips, partial fills, scale-ins or intrabar orders are modeled.
A position still open at the end contributes marks and zero closes. Change
the model only after checking the client. No length of official history or
number of simulated live hours has been assumed.

## Score the right objective

Rules below come from the supplied muniQuant Championship 2026/27 Qualifier
guide. [mq/scoring.py](mq/scoring.py) implements page 3.

These commands use illustrative fields. The second compares two strategies.

```sh
python3 -m mq.scoring 1.5 12 --field -2 3
python3 -m mq.scoring 2.5 5 --compare 1 8
```

- **Pages 1–2.** One unscored practice, then 14 one-shot challenges. Only
  live results score. Starting the 60-minute analysis commits the team to
  automatic live trading for about 17 minutes. One challenge runs at a time.
- **Page 3.** Supply initial equity and every net hourly mark, including flat
  hours. Compute E[h]/E[h−1] − 1, then mean / sample SD × √(252 × 12).
  Cap SR to [−10, 10]. A completed trade opens, spans at least one hourly bar
  and closes. Distinguish order messages, fills and completed positions.
- **Page 3.** For one challenge, exclude unranked, inactive, member and insider
  teams. Use the remaining teams with at least eight completed trades, or
  all remaining teams if none reach eight. For extrema L and H, clip
  1 + 99 × (SR − L)/(H − L) to [1, 100]. Use 50 when H = L.
  Multiply by min(1, trades/8) and round to cents. Zero trades scores zero.
- **Pages 2–3.** Official points are finalized after the deadline. Sum the best
  11 of 14 (maximum 1,100), then use those eleven summed returns to break ties.
  Pass only settled scores to `best_eleven`. Use `None` for an actual miss,
  never for pending results. Preserve dropped runs for research evaluation.

**Unspecified.** Undefined Sharpe (short path or constant returns) and missing
benchmark data raise `Unspecified`. Half-cent ties use local half-up rounding.
The guide does not specify benchmark precision. Use unrounded SR where known.
The scorer withholds the return tie-break if tied scores across the cutoff
could change it or if fewer than eleven returns exist. It sums available
points in the latter case. Treat this as a reconstruction pending confirmation.

### When to pay for more trades

Hypothetical net SRs held fixed, with upper benchmark 3. These are independent
of the five-mark toy path. Reproduce with the rehearsal command.

| Field low | A · SR 2.5, five trades | B · SR 1, eight trades | Higher points |
|---:|---:|---:|---|
| −2 | 56.31 | 60.40 | B |
| −1 | 54.77 | 50.50 | A |

A can earn at most 62.50. Before rounding, the two formulas cross at L = −1.455
for these inputs. Below that value B wins, within the unclipped range. The
real field and both live SRs are unknown. Recheck after costs and one extra
bar of delay. Under this toy model, alternating entry and exit from hour 0
with one-hour latency needs marks through hour 16 to complete eight trades.
Count actual nonoverlapping opportunities with time to exit once the live
horizon is known. Avoid assuming eight orders or eight fills will suffice.

## During an attempt

1. Use an existing draft if present. For each new scored slot run
   `python3 -m mq.journal new c01` before Start, substituting c01 through c14.
   Edit only the blanks in `private/<slot>/before.md`. Use a version that
   identifies saved source, the exact nonsecret settings, and a local data
   identifier. Keep private source and the downloaded History in separate
   private subfolders. Never put credentials in these files.
2. Compare the simple baseline and the best candidate on chronologically
   later observations. Count dates for calendar effects, check news decay
   through first fill, and stress cost and delay for price patterns. Record
   variants tried and the data used to select them. Use this short table.

| Candidate | Rationale | Later net evidence | Expected closes | Costs | Main objection | Decision |
|---|---|---|---|---|---|---|
| Baseline | | | | | | |
| Challenger | | | | | | |

3. After smoke testing, run `python3 -m mq.journal freeze c01` before
   live, substituting the slot. Check `frozen.md`. If a change is necessary,
   preserve the original and record actual deployment and reason afterward.
   If the forecast is missed, mark it missing in the ledger. Never backdate.
4. Edit `after.md`, run `python3 -m mq.journal finish c01` for the slot,
   and update the ledger. Snapshots are exclusive-create, read-only and
   UTC-stamped by this Mac. They document sequence without external attestation.
   Keep one lesson per attempt and identify Jimmy's contribution.

## Checks to repeat

**History, after Jimmy starts (p. 2).** Inspect AI_BOT_GUIDE.md, template,
Python client and data first. Establish actual span, bar clock, news availability,
missing times, fees, lots, exposure rounding, limits, callbacks and exit rules.
One bot initially. All bots share capital and the order limit.

**Practice observations (pp. 2–4).** Check green and Active, first intended
action vs fill time, lot conversion, costs, rejected orders, actual final position,
reported trade count and available equity marks. Reconstruct return and SR
where supported, documenting residuals and missing data. Discrepancies come
before fine strategy comparisons. Agree intervention triggers in advance,
such as unexpected direction, excess lots, repeated rejects or a failed close.

**Fair play (p. 4).** Jimmy controls access, keys, Start and activation. Keep
all secrets out of commands, chat, logs, images, notebooks and Git. Use only
authorized data and the documented client. Through the deadline never share
live paths or headlines with other teams or use theirs, even for finished
challenges. Never bypass controls. Keep the GitHub repository private.
Only reviewed project code, synthetic examples, tests and documentation
belong in Git. Keep organizer files, competition data, access details and
session records on the Mac. Public release requires permission and Jimmy's
review. Recheck separate final rules if invited.
