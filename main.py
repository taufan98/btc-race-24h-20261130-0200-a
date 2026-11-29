"""Dip-ladder scalper for the btc-race-24h-20261130-0200 competition.

Idea
----
cbBTC on 1-minute bars is noisy (typical 1-minute move ~7 bps) but its dips
inside an uptrend tend to bounce a little: buying a sharp 4-bar dip and
selling the bounce a dozen bps higher, in small tranches, earns the spread
while the round-trip cost at this size is only ~12 bps (4 bps fee + 2 bps
slippage per side; price impact on a $100 order is negligible against a
~$600k pool depth). The trend filter is the whole edge: dips are only bought
while the close sits above its 120-bar average, so the bot stays out of
sustained downtrends where dip-buying bleeds. Each tranche is managed on its
own: sold at +12 bps over its own fill price, cut at -70 bps, or aged out
after 180 bars, one lot per bar, oldest first.

All arithmetic is integer (prices are u64 ints at price_scale 5), so the two
graded executions produce identical action logs. No randomness, no clock,
no network, no files: the only state is the bar history and the lot book,
both rebuilt from the batches and fills the harness sends.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- strategy parameters (tuned on the frozen dev window, checked for
# --- robustness on a second, independent 24h window: every neighbour of
# --- these values was profitable on both) ---
TRANCHE_QUOTE = 100_000_000  # $100 per buy, in micro-USDC (quote units)
MAX_LOTS = 10                # at most 10 tranches open -> $1,000 max exposure
DIP_BARS = 4                 # dip measured over this many bars
DIP_BPS = 13                 # buy when the 4-bar close return <= -13 bps
TAKE_PROFIT_BPS = 12         # sell a lot at +12 bps over its fill price
STOP_LOSS_BPS = 70           # cut a lot at -70 bps over its fill price
MAX_HOLD_BARS = 180          # or age it out after 180 bars
COOLDOWN_BARS = 5            # wait this long after the last lot is sold
SMA_BARS = 120               # trend filter: close must be >= this average
MAX_SLIPPAGE_BPS = 100       # generous cap; 1-minute moves rarely exceed it


class LotBook:
    """Lots that actually filled, oldest first, plus orders in flight."""

    def __init__(self):
        # [qty (base units, int), fill price (int), entry seq, exiting?]
        self.lots = []
        # client_id -> notional (quote units) of buys decided but not yet filled
        self.pending_buys = {}
        self.pending_spend = 0
        # client_id -> lot being sold by an order decided but not yet filled
        self.pending_sells = {}
        self.last_empty_seq = -10 ** 9

    def note_buy(self, cid, notional):
        self.pending_buys[cid] = notional
        self.pending_spend += notional

    def note_sell(self, cid, lot):
        self.pending_sells[cid] = lot

    def reconcile(self, batch, seq):
        """Fold this batch's fills into the book."""
        for fill in batch.get("fills", []):
            cid = fill.get("client_id")
            if fill.get("status") == "filled":
                if cid in self.pending_buys:
                    notional = self.pending_buys.pop(cid)
                    self.pending_spend -= notional
                    self.lots.append(
                        [int(fill["qty"]), int(fill["price"]),
                         int(fill["decided_bar"]), False]
                    )
                elif cid in self.pending_sells:
                    lot = self.pending_sells.pop(cid)
                    if lot in self.lots:
                        self.lots.remove(lot)
                    if not self.lots:
                        self.last_empty_seq = seq
            else:  # rejected: the order never happened
                if cid in self.pending_buys:
                    self.pending_spend -= self.pending_buys.pop(cid)
                elif cid in self.pending_sells:
                    self.pending_sells.pop(cid)[3] = False

    def open_count(self):
        return len(self.lots) + len(self.pending_buys)


class Bot:
    def __init__(self):
        self.closes = []  # int closes, in arrival order (one per bar present)
        self.book = LotBook()

    def on_batch(self, state, batch):
        seq = state.seq
        self.book.reconcile(batch, seq)

        if state.warming_up:
            return []

        bar = state.latest.get(SYMBOL)
        if bar is None:
            return []
        close = int(bar["c"])
        self.closes.append(close)

        # --- exits: oldest lot first, at most one sell per batch ---
        for lot in self.book.lots:
            if lot[3]:
                continue
            qty, cost, entry_seq, _ = lot
            gain_bps = (close - cost) * 10_000 // cost
            if gain_bps >= TAKE_PROFIT_BPS:
                lot[3] = True
                return [self._sell(state, lot)]
            if gain_bps <= -STOP_LOSS_BPS or seq - entry_seq >= MAX_HOLD_BARS:
                lot[3] = True
                return [self._sell(state, lot)]
            break  # only the oldest lot is eligible each bar

        # --- entries: dip inside an uptrend ---
        if self.book.open_count() >= MAX_LOTS:
            return []
        if seq - self.book.last_empty_seq < COOLDOWN_BARS:
            return []
        if len(self.closes) <= DIP_BARS:
            return []
        if self.closes[-1] == self.closes[-2]:
            return []  # flat bar: no signal
        dip_bps = (close - self.closes[-1 - DIP_BARS]) * 10_000 // self.closes[-1 - DIP_BARS]
        if dip_bps > -DIP_BPS:
            return []
        window = self.closes[-SMA_BARS:]
        if close * len(window) < sum(window):
            return []  # below the 120-bar average: not an uptrend dip
        spendable = state.cash - self.book.pending_spend
        if spendable < TRANCHE_QUOTE:
            return []
        cid = state.client_id()
        self.book.note_buy(cid, TRANCHE_QUOTE)
        return [{
            "side": "buy",
            "client_id": cid,
            "symbol": SYMBOL,
            "notional_quote_units": TRANCHE_QUOTE,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]

    def _sell(self, state, lot):
        holding = state.positions.get(SYMBOL)
        held = holding.qty if holding is not None else 0
        qty = min(lot[0], held)
        cid = state.client_id()
        self.book.note_sell(cid, lot)
        return {
            "side": "sell",
            "client_id": cid,
            "symbol": SYMBOL,
            "qty": qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
