# Challenge log

I use the qualifier’s reported return, full-session Sharpe and completed trade count for each round. Each simulation starts fresh. Replay comparisons are hypothetical.

## Challenge 1 · Three-day reversal

**Return +0.61% · Sharpe 1.35 · 24 trades**

I bought after three straight down days and shorted after three up days. My longs carried the round while my shorts lost money. I now check each side separately.

## Challenge 2 · Macro and trade policy

**Return +1.26% · Sharpe 2.97 · 19 trades**

I traded when macro and trade policy news agreed, starting with one lot and adding a second in the afternoon. My afternoon trades earned more before costs, but my morning trades earned more per lot-hour.

## Challenge 3 · Month-end inventories

**Return +0.96% · Sharpe 1.85 · 25 trades**

Around the turn of the month, I bought on negative pre-open inventory news and shorted when it was absent. My longs won less often than my shorts but earned nearly four times as much.

## Challenge 4 · Negative news after a rise

**Return +0.26% · Sharpe 2.06 · 29 trades**

I shorted negative supply, energy or geopolitical news only when the price was above its level four days earlier. In replay, that filter cut my orders from 102 to 58 and slightly improved profit.

## Challenge 5 · Delayed trade policy signal

**Return +3.74% · Sharpe 3.48 · 67 trades**

I waited one extra trading day, then shorted two lots on strong negative trade policy news or bought one otherwise. When I replayed the same signals at the first opportunity, the strategy lost money.

## Challenge 6 · Midday analyst news

**Return +0.41% · Sharpe 1.68 · 63 trades**

I bought on the first positive midday analyst report. In replay, my three-hour exit had a higher Sharpe than a two-hour exit with immediate fills. When I delayed both fills by an hour, two hours worked better.

## Challenge 7 · Energy costs and price reversals

**Return +0.21% · Sharpe 0.43 · 66 trades**

I traded against energy cost news and three-day price streaks, doubling up when both signals agreed. They agreed only five times. In replay, I earned more with a one-lot cap at every delay I tested.

## Challenge 8 · Friday demand

**Return +1.89% · Sharpe 4.39 · 29 trades**

I used Thursday’s after-close demand news to size Friday’s trade. I bought three lots if there was no negative report, shorted one on a strong negative and skipped weak negatives. Six longs made up 69% of my profit, so I’m cautious about sizing up again.

## Challenge 9 · Shorting intraday rallies

**Return -0.06% · Sharpe -0.38 · 24 trades**

I shorted rallies of at least 1% over three hours and covered three hours later. My trades earned $191 before $775.75 in spread costs. I now check how much the average move can shrink before costs erase the profit.

## Challenge 10 · Production, macro and calendar

**Return +0.18% · Sharpe 0.45 · 60 trades**

I shorted strong positive production news, bought negative macro news and shorted near month-end or month-start when neither fired. Production earned $4,139.75. The other signals gave back $2,378, so I now check whether each addition improves Sharpe across delays.

## Challenge 11 · Tuesday supply news

**Return +1.22% · Sharpe 3.21 · 34 trades**

I bought one lot on positive Tuesday pre-open supply disruption news and shorted two when a valid batch had none. In a replay at the same fills, the second short lot added $3,729.50. With only nine shorts, I’d want more evidence before using that size again.

## Challenge 12 · Daily reversal

**Return +0.56% · Sharpe 1.24 · 25 trades**

I bought below the average of the closes four and five days earlier and shorted above it, skipping trades when a daily move of 1% or more gave the opposite signal. A delayed account check blocked a reversal but left me short, so I closed the lot manually. I now check exits separately when a signal expires.

## Challenge 13 · Tuesday news and four-day reversals

**Return +2.10% · Sharpe 4.56 · 14 trades**

I bought two lots on Tuesdays when both news windows arrived and there was no positive geopolitical headline after Monday’s close. Otherwise I traded one lot against four straight daily moves. In a replay at the same fill prices, the second lot added $8,985.75 across seven trades.

## Challenge 14 · Weekdays and inventory news

**Return +0.80% · Sharpe 2.74 · 87 trades**

I went long for Friday and short for Monday. A single morning inventory report could change my direction until the evening. In matched replays, inventory alone earned less but had a higher median Sharpe than my combined rule (3.77 vs. 3.10).

## Research changes through round 14

- I now compare each rule with a one-lot version and check whether it still makes money without its best trade.
- I test news signals against trading the same weekday regardless of the headline.
- I replay a missed or false signal to check whether I still close eight trades.
- I compare the strongest weekday signal with one from a different news category.
- I replay orders with measured delays and check how much the timing changes my choice.
- I compare custom rules with the full set I tested and check how each fares without its best week.
- I keep a forecast and a post-round review for every attempt.
- I check my completed trade count against the fills. A reversal closes one trade, while adding to the same position closes none.
