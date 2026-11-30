"""Walk-forward validation for the dip-recovery bot (main.ts).

Reproduces the numbers in VALIDATION.md from the kit's own bars files
(pass them as arguments; the defaults are the unpacked-kit paths used for
this build, the second one under /tmp and therefore ephemeral).

    python3 validation/walkforward.py [dev-bars.ndjson.gz] [shifted-bars.ndjson.gz]

Method
------
* One continuous series is built from the shifted 24h window followed by the
  dev window's tail (30.8h, 1848 bars). The shifted window is the same
  recording moved -6.8h, so it overlaps the dev window by 17.2h: it is a
  consistency check, NOT an independent held-out set. This is stated, not
  hidden, in VALIDATION.md.
* The series is cut into six 308-bar blocks. For each fold k >= 1 the
  parameter grid is scored on blocks 0..k-1 (train) and the best set is scored
  on block k (test). Ties fall back to the shipped defaults.
* Fills follow the kit's model: an order decided on bar i fills at bar i+1's
  open, with a 4 bps fee, 2 bps slippage and constant-product impact against
  that bar's open depth. All amounts are paper USDC from a $1,000 start.
* The strategy logic here mirrors main.ts line for line, including the risk
  controls (2% hard stop, 1.5% trailing stop, 2.75% take-profit, at most 4
  filled entries, 120-bar cooldown, size halved while equity is 2%+ below its
  peak, no new entries at a 5% equity drawdown).
"""
import gzip
import json
import math
import statistics
import sys

DEV = '/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-kit/dataset/bars/CBBTC.ndjson.gz'
OOS = '/home/hatch/workspace/makefun/btc-race-4h-20261129-1500-kit/btc-race-4h-20261129-1500-kit/dataset/bars/CBBTC.ndjson.gz'

GRID = [(d, r, tp, ts)
        for d in (0.012, 0.015, 0.018)
        for r in (0.002, 0.003, 0.005)
        for tp in (0.025, 0.0275, 0.03)
        for ts in (0.012, 0.015, 0.02)]
DEFAULT = (0.012, 0.002, 0.0275, 0.015)


def load_raw(path):
    bars = []
    with gzip.open(path, 'rt') as f:
        for line in f:
            bars.append(json.loads(line))
    return bars


def prep(raw):
    closes = [int(b['c']) / 1e5 for b in raw]
    opens = [int(b['o']) / 1e5 for b in raw]
    depths = [int(b['o_depth'][0]) / 1e6 for b in raw]
    return closes, opens, depths


class Strat:
    """The bot's decision logic, parameterised for the grid sweep."""

    def __init__(self, drop=0.015, rec=0.003, tp=0.0275, ts=0.015, sl=0.02,
                 cooldown=120, max_entries=4):
        self.drop, self.rec, self.tp, self.ts, self.sl = drop, rec, tp, ts, sl
        self.cooldown, self.max_entries = cooldown, max_entries
        self.peak = 0.0
        self.entries = 0
        self.last_exit = -10 ** 9
        self.was_flat = True
        self.peak_eq = 1000.0

    def decide(self, st):
        i = st['idx']
        closes = st['closes']
        eq = st['equity']
        self.peak_eq = max(self.peak_eq, eq)
        if st['qty'] <= 0:
            self.peak = 0.0
            self.was_flat = True
            if i < 241 or self.entries >= self.max_entries:
                return []
            if i - self.last_exit < self.cooldown:
                return []
            if eq < self.peak_eq * 0.95:
                return []  # drawdown halt
            hi = max(closes[i - 240:i])
            dip = closes[i] < hi * (1 - self.drop) and closes[i] / closes[i - 30] - 1 > self.rec
            mom = self.entries == 0 and closes[i] / closes[i - 120] - 1 > 0.01
            if dip or mom:
                frac = 0.5 if eq < self.peak_eq * 0.98 else 1.0
                return [('buy', st['cash'] * frac)]
            return []
        if self.was_flat:
            self.entries += 1
            self.was_flat = False
        self.peak = max(self.peak, closes[i])
        entry = st['cost'] / st['qty'] if st['qty'] > 0 else closes[i]
        if (closes[i] > entry * (1 + self.tp)
                or closes[i] < self.peak * (1 - self.ts)
                or closes[i] < entry * (1 - self.sl)):
            self.last_exit = i
            return [('sell', 1.0)]
        return []


def run(raw, strat):
    closes, opens, depths = prep(raw)
    cash = 1000.0
    qty = 0.0
    cost = 0.0
    pending = []
    curve = []
    fills = []
    n = len(raw)
    for i in range(n):
        if pending:
            op = opens[i]
            depth = depths[i]
            for side, amt in pending:
                if side == 'buy':
                    notional = min(amt, cash)
                    if notional >= 1.0:
                        fee = notional * 0.0004
                        net = notional - fee
                        fill_px = op * 1.0002 * (1 + net / depth)
                        qty += net / fill_px
                        cost += notional
                        cash -= notional
                        fills.append((i, 'BUY', round(fill_px), round(cash, 2)))
                else:
                    q = qty * amt
                    if q > 0:
                        gross = q * op
                        fill_px = op * 0.9998 / (1 + gross / depth)
                        proceeds = q * fill_px * (1 - 0.0004)
                        qty -= q
                        cost *= (1 - amt)
                        cash += proceeds
                        fills.append((i, 'SELL', round(fill_px), round(cash, 2)))
            pending = []
        curve.append(cash + qty * closes[i])
        if i < n - 1:
            st = dict(idx=i, closes=closes, cash=cash, qty=qty, cost=cost,
                      equity=curve[-1])
            pending = strat.decide(st) or []
    if qty > 0:  # final flatten at the last close, same costs as any sell
        gross = qty * closes[-1]
        fill_px = closes[-1] * 0.9998 / (1 + gross / depths[-1])
        cash += qty * fill_px * (1 - 0.0004)
        fills.append((n - 1, 'FLAT', round(fill_px), round(cash, 2)))
    return dict(pnl=cash - 1000.0, curve=curve, fills=fills)


def block_metrics(curve, lo, hi):
    seg = curve[lo:hi]
    start = curve[lo - 1] if lo > 0 else 1000.0
    pnl = seg[-1] - start
    peak = start
    mdd = 0.0
    for v in seg:
        peak = max(peak, v)
        mdd = max(mdd, 1 - v / peak)
    rets = [math.log(seg[j] / seg[j - 1]) for j in range(1, len(seg))]
    sharpe = statistics.mean(rets) / statistics.pstdev(rets) if len(rets) > 1 and statistics.pstdev(rets) > 0 else 0.0
    return pnl, mdd, sharpe


def metrics(curve):
    peak = 1000.0
    mdd = 0.0
    for v in curve:
        peak = max(peak, v)
        mdd = max(mdd, 1 - v / peak)
    rets = [math.log(curve[j] / curve[j - 1]) for j in range(1, len(curve))]
    sharpe = statistics.mean(rets) / statistics.pstdev(rets) if len(rets) > 1 and statistics.pstdev(rets) > 0 else 0.0
    return mdd, sharpe


def dist(p, q):
    return sum(abs(a - b) for a, b in zip(p, q))


def main():
    dev_path = sys.argv[1] if len(sys.argv) > 1 else DEV
    oos_path = sys.argv[2] if len(sys.argv) > 2 else OOS
    dev_raw = load_raw(dev_path)
    oos_raw = load_raw(oos_path)
    combo_raw = oos_raw + [b for b in dev_raw if b['t'] > oos_raw[-1]['t']]
    print('bars: dev %d, shifted %d, combined %d' % (len(dev_raw), len(oos_raw), len(combo_raw)))

    print('\n=== shipped defaults %s (realised PnL, after flatten) ===' % (DEFAULT,))
    for name, raw in (('dev 24h', dev_raw), ('shifted 24h', oos_raw), ('combined 30.8h', combo_raw)):
        r = run(raw, Strat(*DEFAULT))
        mdd, sh = metrics(r['curve'])
        rt = sum(1 for f in r['fills'] if f[1] == 'SELL')
        print('%s: PnL $%+.2f maxDD %.2f%% Sharpe/bar %.4f round-trips %d fills %s'
              % (name, r['pnl'], mdd * 100, sh, rt, r['fills']))

    n_blocks, block_len = 6, 308
    curves = {p: run(combo_raw, Strat(*p))['curve'] for p in GRID}
    print('\n=== walk-forward: 6 blocks x 308 bars (test PnL is mark-to-market) ===')
    for k in range(1, n_blocks):
        lo, hi = k * block_len, min((k + 1) * block_len, len(combo_raw))
        best, best_key = None, None
        for p in GRID:
            train = sum(block_metrics(curves[p], j * block_len,
                                      min((j + 1) * block_len, len(combo_raw)))[0]
                        for j in range(k))
            key = (round(train, 6), -dist(p, DEFAULT))
            if best_key is None or key > best_key:
                best_key, best = key, p
        test_pnl, test_mdd, test_sh = block_metrics(curves[best], lo, hi)
        print('fold %d: train $%+.2f -> %s; test block %d $%+.2f maxDD %.2f%% Sharpe/bar %.4f'
              % (k, best_key[0], best, k, test_pnl, test_mdd * 100, test_sh))

    print('\n=== sensitivity: realised PnL across the %d-point grid ===' % len(GRID))
    for name, raw in (('combined', combo_raw), ('dev', dev_raw)):
        pnls = sorted(run(raw, Strat(*p))['pnl'] for p in GRID)
        print('%s: min $%+.2f median $%+.2f max $%+.2f; shipped defaults $%+.2f'
              % (name, pnls[0], pnls[len(pnls) // 2], pnls[-1],
                 run(raw, Strat(*DEFAULT))['pnl']))

    print('\n=== shipped defaults, per-block (combined, mark-to-market) ===')
    rc = run(combo_raw, Strat(*DEFAULT))
    for k in range(n_blocks):
        lo, hi = k * block_len, min((k + 1) * block_len, len(combo_raw))
        pnl, mdd, sh = block_metrics(rc['curve'], lo, hi)
        nf = sum(1 for f in rc['fills'] if lo <= f[0] < hi)
        print('block %d [%d,%d): PnL $%+.2f maxDD %.2f%% Sharpe/bar %.4f fills %d'
              % (k, lo, hi, pnl, mdd * 100, sh, nf))


if __name__ == '__main__':
    main()
