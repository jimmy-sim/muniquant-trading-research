"""Run with python3 -m mq.rehearse. Only the built-in fixture is used."""

from .replay import Config, fixture, replay
from .scoring import full_path_sharpe, points


def main() -> None:
    print("OFFLINE | invented hourly closes and news | no live connection")
    print("Start 1000, exposure 20%, 1 unit/lot, 10-lot cap, delay 1h, 100 bp per side")
    print("Mark old lots -> fill prior instruction -> observe news and choose target")
    print("hour  close  prior  mark P&L  fill  cost  lots   equity  closed  news -> target")
    path = replay(fixture())
    for r in path:
        prior = "-" if r.source is None else f"h{r.source}"
        print(f"  h{r.bar.hour}  {r.bar.close:5}  {prior:>5}  {r.pnl:8.2f}  {r.fill_lots:+4}"
              f"  {r.cost:4.2f}  {r.lots:4}  {r.equity:7.2f}  {r.completed:6}"
              f"    {r.bar.news:+2} -> {r.target:+2}")
    print("\nTiming check | no profit on 100 -> 110. Exit at 112 nets 2 - 1.10 - 1.12.")
    print("Delay  bp/side  gross    cost     net    return   capped SR  completed")
    for delay, bps in [(1, 0), (1, 100), (2, 100)]:
        c = Config(delay=delay, cost_bps=bps)
        rows = replay(fixture(), c)
        gross = sum(r.pnl for r in rows)
        fees = sum(r.cost for r in rows)
        net = rows[-1].equity - c.start_equity
        sr = full_path_sharpe(r.equity for r in rows)
        print(f"  {delay}h    {bps:5}  {gross:+5.2f}  {fees:6.2f}  {net:+6.2f}"
              f"  {net / c.start_equity:+8.3%}  {sr:+10.2f}  {rows[-1].completed:9}")
    print("Four returns only. This checks accounting, not predictability.")
    print("\nGuide p. 3 | example A", points(1.5, 12, -2, 3),
          "| example B", points(2.5, 4, -2, 3))
    print("Separate hypothetical fields | A = SR 2.5 / 5 closes, B = SR 1 / 8 closes")
    print("   low  high      A      B  higher points")
    for lo in (-3, -2, -1, 0):
        a, b = points(2.5, 5, lo, 3), points(1, 8, lo, 3)
        print(f"{lo:6}  {3:4}  {a:5.2f}  {b:5.2f}  {'A' if a > b else 'B' if b > a else 'tie'}")
    print("Scenarios only. Actual benchmarks and official results are unknown.")


if __name__ == "__main__":
    main()
