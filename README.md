# Munich Quant Championship 2026/27

I had 60 minutes per qualifier round to study a synthetic market and pick a strategy for 170 simulated days. I finished 13 of 14 rounds in profit and completed 566 trades. Every round started with a fresh account.

My first question is how much of a move I can actually trade. In the [sample replay](mq/replay.py), I see the signal at 100, buy at 110 and sell at 112. One hour later, those fills would be 112 and 109. That takes gross P&L from +2 to −3.

## Run it locally

With Python 3.10+, I can summarize my [reported results](CHALLENGELOG.md), replay that trade, compare strategies on synthetic data and run the tests offline.

```sh
python3 -m mq.results
python3 -m mq.rehearse
python3 -m mq.research demo --fresh
python3 -m unittest discover -s tests -q
```

## How I pick a rule

I compare each idea with a simpler rule. Does it still win if my order is late or I remove the best trade? I write down what would change my mind before I test the shortlist on unseen dates.

I chose the rules and position sizes and operated the bots. I used coding assistance for the research tools, tests and fill checks. The results command reads my challenge log. The demos use synthetic fixtures. Raw market data, API keys and live logs stay out of Git.

[Research notes](RESEARCH.md) · [Round checklist](OPERATOR.md) · [News exercise](training/README.md)
