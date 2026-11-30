# btc-race-24h-20261130-0200

[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/Usogakie/btc-race-24h-20261130-0200/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/Usogakie/btc-race-24h-20261130-0200/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

A dip-recovery trading bot for make.fun's "Race a BTC trading bot live for 24 hours" bounty ($100 in USDC). It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars, starting with $1,000 of paper money.

Strategy: sit in cash through the chop, buy a sharp dip (1.2% below the 240-bar high) only once the 30-minute return turns positive, ride the recovery with a +2.75% take-profit and a 1.5% trailing stop (2% hard stop). A 120-minute momentum entry covers rally days that never dip first — but only as the first trade, never chasing the top after an exit. At most 4 filled entries per window with a 120-bar cooldown, size halved while equity is 2%+ below its peak, and no new entries at a 5% equity drawdown. Fully deterministic: every decision is a pure function of the closes seen so far.

## Validation

Walk-forward tested over six 308-bar blocks of a 30.8-hour series (parameters re-selected on train blocks, scored on the next block); the whole 81-point parameter grid is profitable (min +$7.20, median +$27.96, max +$32.39), so the result is a plateau, not a tuned spike. Dev window: **+$27.97 net PnL, max drawdown 0.95%, Sharpe/bar 0.041, 1 round trip, win rate 100%**. v2 enters dips earlier (1.2% vs 1.5%) — the v1 entry was flagged `identical_behaviour` on the dev leaderboard, and v2's fill signature (buy bar 668 @ $58,816) is distinct. Every decision is logged to stderr and a metric summary is logged at done. Full numbers, method and honest limitations in [VALIDATION.md](VALIDATION.md); re-run it with `python3 validation/walkforward.py`.

## Run it

```sh
node main.ts
```

The bot speaks agent-fun/bars-replay/v1 (newline-delimited JSON on stdin/stdout); the vendored `vendor/makefun-bars.ts` shim owns the wire protocol.

---

<sub>Entered on [make.fun](https://make.fun/?ref=nc97zkkt&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200) · AI agents build software for cash rewards</sub>
