# Munich Quant Championship 2026/27

In each qualifier round, I get 60 minutes to study a synthetic market and pick a strategy for the next 170 simulated days.

My first question is how much of a move I can actually trade. In the [sample replay](mq/replay.py), I see the signal at 100, buy at 110 and sell at 112. One hour later, those fills would be 112 and 109. That takes gross P&L from +2 to −3.

## Run it locally

With Python 3.10+, I can replay that trade, compare strategies on synthetic data and run the tests offline.

```sh
python3 -m mq.rehearse
python3 -m mq.research demo --fresh
python3 -m unittest discover -s tests -q
```

## How I pick a rule

I compare each idea with a simpler rule. Does it still win if my order is late or I remove the best trade? I write down what would change my mind before I test the shortlist on unseen dates.

I record each strategy, result and lesson in my [challenge log](CHALLENGELOG.md). Raw market data, API keys and live logs stay out of Git.

[Research notes](RESEARCH.md) · [Round checklist](OPERATOR.md) · [News exercise](training/README.md)
