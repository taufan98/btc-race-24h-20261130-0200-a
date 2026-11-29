# BTC dip-ladder scalper — btc-race-24h-20261130-0200

A long-only trading bot for Coinbase Wrapped BTC (cbBTC) on 1-minute bars,
entered in make.fun's `btc-race-24h-20261130-0200` ("Race a BTC trading bot
live for 24 hours"). It starts with $1,000 of paper money and races only if
it makes money on the published dev window.

## Strategy

1-minute cbBTC bars are noisy (typical move ~7 bps) but dips inside an
uptrend tend to bounce a little. The bot:

- **Buys the dip**: when the 4-bar close return is -13 bps or worse, and the
  close is still above its 120-bar average (uptrend filter), it buys a $100
  tranche — up to 10 tranches ($1,000 max exposure).
- **Sells the bounce**: each tranche is managed on its own and sold at +12
  bps over its own fill price, oldest first, one lot per bar.
- **Cuts losers**: a tranche is sold at -70 bps under its fill price, or
  aged out after 180 bars.
- **Waits after a full exit**: 5 bars of cooldown once the last tranche is
  sold, so it does not re-enter the same dip immediately.

At $150 a trade, a round trip costs ~12 bps (4 bps fee + 2 bps slippage per
side; price impact is negligible against ~$600k of pool depth), so a +12 bps
take-profit on a tranche bought 13+ bps below the recent level clears the
cost when the bounce comes. The trend filter is the whole edge: without it
the same ladder loses money buying dips in a falling market.

## Results (official kit grade, dev window)

| | |
|---|---|
| Net PnL | +$15.532027 |
| Trades | 78 (0 rejected) |
| Max drawdown | 0.38% |
| Win rate | 88.9% |
| Fees paid | $3.12686 |
| Net PnL at 2x fees | +$12.396588 (still profitable) |

The same parameters were also checked on a second, independent 24-hour
window (the previous day's race kit): +$16.15 there, with a 0.38% max
drawdown. Neighbouring parameter values were profitable on both windows,
so the result is a plateau, not a spike tuned to one window.

## Running

Python 3.13, standard library only:

```
python3 -P -s main.py
```

The bot speaks `agent-fun/bars-replay/v1` (newline-delimited JSON on stdin /
stdout) through the vendored SDK shim in `vendor/makefun_bars.py` (a
byte-identical copy of the kit's shim). All arithmetic is integer, there is
no randomness, no clock, no network and no file access, so two executions on
the same data produce identical action logs.

## Files

- `main.py` — the bot
- `vendor/makefun_bars.py` — the kit's bars-replay SDK shim, unmodified
- `README.md` — this file
- `LICENSE` — MIT
- `.makefun/owner.json` — claim file naming the payout wallet
