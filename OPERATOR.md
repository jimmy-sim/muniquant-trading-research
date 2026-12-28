# My round checklist

## Before I press Start

- [ ] Set aside two hours. Check power, Wi-Fi and sleep settings.
- [ ] Confirm the round, zero lots, no orders, stops or targets, and no other trading process. Pause old bots. Recheck after Start.
- [ ] Keep my key in the hidden Terminal prompt. Start is irreversible. The live simulation begins automatically after 60 minutes.

## My first hour

| Minutes | Task |
| --- | --- |
| 0–5 | Open History locally. Check the guide, client, bar times, costs and position limits. |
| 5–15 | Write down my hypothesis and what would disprove it. Run the [screen](RESEARCH.md#when-an-attempt-starts). |
| 15–35 | Check the break-even move, late fills, missing news and one lot. Remove the best trade and best week separately. Include every custom variant in the [comparison](RESEARCH.md#how-much-did-the-search-help). |
| 35–45 | Compare each extra signal or change in size under [separate timing samples](RESEARCH.md#does-my-choice-depend-on-the-session). [Check the Sharpe lead](RESEARCH.md#did-the-extra-trades-help) outside every five-day stretch and the points I could add. Record my choice, fallback and what would change my mind. Reveal the final block once. Check drawdown and completed trades. |
| 45–55 | Choose size, exit and stop conditions. Test the exact callback offline. Save the rule, forecast and inputs needed to replay the alternative. |
| 55–60 | Launch locally. Verify account, feed and active bots before the first order. |

## Live

- [ ] **Personal key** — Keep every named bot paused. Use fresh account checks and verify the authenticated feed.
- [ ] **Bot key** — Only my chosen bot should be green and Active. Advance checks require exclusive control.
- [ ] Watch the first fill, positions, rejects, completed trades and time left. If the browser drops, reload it and leave the client running.
- [ ] **Expired signal** — With exclusive control, test the exit option before launch. If it triggers, verify the exit and wait for current ticks. An expired signal alone does not mean my position closed.
- [ ] **Emergency stop** — Stop the local process with Control-C. For a bot key, deactivate the bot too. Open positions remain. Check pending fills, orders and lots before closing anything manually.
- [ ] If the stopped bot left a position and there are no pending orders, use **Close position** once. Verify **0 lots** and **No open orders** before moving on.

## After the close

- [ ] Confirm I’m flat with no open orders. Reconcile the last tick, fills and equity with the platform. Leave unavailable figures pending.
- [ ] [Review the round](RESEARCH.md#between-attempts) and test improvements, including after wins. For each finding, record what I changed, why I kept the current approach or which evidence I still need.
- [ ] Add my strategy, return, Sharpe, completed trades and one lesson to the [challenge log](CHALLENGELOG.md). Keep keys, official files, prices, headlines and logs private.

Timing, scoring and fair play follow the qualifier guide (pp. 1–4). Account and client behavior follow the round’s bot guide (§§5–6).
