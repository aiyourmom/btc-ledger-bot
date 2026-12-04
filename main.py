# BTC Ledger bot: 16-step breakout, 100bp threshold, 33% of total holdings per asset.
#
# Strategy (see STRATEGY.md for the full write-up): for each of ETH, SOL and RAY quoted
# in BTC, buy 33% of total holdings when the close breaks 1.00% above the highest close
# of the previous 16 fifteen-minute candles, and sell the whole position when the close
# breaks 1.00% below the lowest close of the previous 16 candles. Otherwise hold (stay
# in BTC, the numeraire, which cannot draw down). No randomness, no clock, no network:
# the same candle lines always give the same decisions.
#
# Why this shape: the practice window (1-4 Dec 2026, 288 steps) is 54 hours of flat chop
# followed by one sharp 12-hour rise in all three ratios; the naive 1-candle momentum
# baseline scores 0.62 (440 trades, 0.23 BTC of fees). A slow 16-step breakout with a
# 1% threshold stays flat through the chop, enters the rise early, and never sells into
# it. On the practice window it scores 1.0563 (final 1.0773 BTC, worst drawdown 1.95%,
# 3 trades); on the mirror image of the window (every return negated, a down regime) it
# makes no trade at all and scores exactly 1.0000. The exit is symmetric, so a rise
# that reverses gets sold early instead of ridden down.
#
# State: the bot keeps a full replica of the replay's ledger from the lines it has seen
# and its own decisions, using the same integer arithmetic as the rules (no float ever):
# the BTC balance, each position's quantity, each asset's latest close, and the orders
# still waiting to fill. A pending order fills at the next candle's open only when the
# asset's next line closes exactly one step later; a later line means the order was
# rejected (no candle) and nothing changed. Buys are gated on the balance less the buys
# already waiting, with 1% headroom, so the replay never rejects one the bot counted on.
#
# The grader runs `python3 -P -s /bot/main.py` with this directory mounted at /bot.
# Python 3.13, standard library only. One JSON object per line in, one decision line out,
# flushed at once, until end of input.

import json
import sys

STEP_MS = 15 * 60_000
LOOKBACK = 16
THRESHOLD_BP = 100
BUY_PCT = 33
SELL_PCT = 100
START_PBTC = 10 ** 12
QTY_PER_UNIT = 10 ** 12
FEE_BPS = 30
BPS = 10_000
HOLD = {"action": "hold"}


def value(qty, price):
    """The pBTC qty units are worth at price pBTC per unit (floor, as the rules)."""
    return (qty * price) // QTY_PER_UNIT


def after_fee(x):
    """x less the 0.3% fee (floor, as the rules)."""
    return (x * (BPS - FEE_BPS)) // BPS


class AssetState:
    """One asset's view: its closes, whether a position is held, and the order decided
    on its last line that has not resolved yet (None, or (side, t))."""

    __slots__ = ("hist", "held", "pend")

    def __init__(self):
        self.hist = []
        self.held = False
        self.pend = None


class Ledger:
    """The bot's replica of the replay's balances, from the lines seen and the decisions
    made. Pure integer arithmetic, exactly the rules' formulas."""

    def __init__(self):
        self.btc = START_PBTC
        self.qty = {}
        self.latest = {}
        self.pending = []  # {"asset", "side", "amount", "t"}; buy amount is spend, sell is qty
        self.views = {}

    def view(self, asset):
        v = self.views.get(asset)
        if v is None:
            v = AssetState()
            self.views[asset] = v
            self.qty[asset] = 0
        return v

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def waiting_buys(self):
        return sum(p["amount"] for p in self.pending if p["side"] == "buy")

    def resolve_pending(self, asset, t, open_):
        """Apply or drop this asset's pending order now that its next line arrived: it
        filled at this candle's open only when the line closes exactly one step after
        the line the order was decided on; a later line means it was rejected."""
        v = self.view(asset)
        pend = v.pend
        if pend is None:
            return
        v.pend = None
        side, decided_t = pend
        if t != decided_t + STEP_MS:
            self.pending = [p for p in self.pending if not (p["asset"] == asset and p["t"] == decided_t)]
            return
        for i, p in enumerate(self.pending):
            if p["asset"] == asset and p["t"] == decided_t:
                del self.pending[i]
                break
        else:
            return
        if side == "buy":
            spend = p["amount"]
            q = (after_fee(spend) * QTY_PER_UNIT) // open_
            if q == 0:
                return
            self.btc -= spend
            self.qty[asset] += q
            v.held = True
        else:
            q = p["amount"]
            gross = value(q, open_)
            self.btc += after_fee(gross)
            self.qty[asset] -= q
            if self.qty[asset] <= 0:
                self.qty[asset] = 0
                v.held = False


def decide(ledger, line):
    """The decision for one candle line. A line that cannot be read is answered hold,
    so the bot stays in lockstep whatever comes."""
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return HOLD
    if not isinstance(c, dict):
        return HOLD
    asset, t, open_, close = c.get("asset"), c.get("t"), c.get("open"), c.get("close")
    if not isinstance(asset, str) or type(t) is not int:
        return HOLD
    if asset not in ("ETH", "SOL", "RAY"):
        # The universe is ETH, SOL and RAY; a line for anything else is answered
        # hold without creating state for it.
        return HOLD
    if not (
        isinstance(open_, str)
        and open_.isascii()
        and open_.isdigit()
        and isinstance(close, str)
        and close.isascii()
        and close.isdigit()
    ):
        return HOLD
    # A U64 has at most 20 digits; a longer string would pass int()'s digit limit only
    # to compare nonsense.
    if len(open_) > 20 or len(close) > 20:
        return HOLD
    o, k = int(open_), int(close)
    if o <= 0 or k <= 0:
        return HOLD
    v = ledger.view(asset)
    # The order decided on this asset's previous line filled at this candle's open
    # only when this is the very next step; otherwise it was rejected.
    ledger.resolve_pending(asset, t, o)
    ledger.latest[asset] = k
    v.hist.append(k)
    if len(v.hist) <= LOOKBACK:
        return HOLD
    prev = v.hist[:-1][-LOOKBACK:]
    hi = max(prev)
    lo = min(prev)
    if not v.held and k > hi + hi * THRESHOLD_BP // BPS:
        # Breakout up: buy a third of total holdings, if the balance covers it less
        # the buys already waiting, with 1% headroom for the replica's rounding.
        e = ledger.equity()
        spend = e * BUY_PCT // 100
        if spend <= (ledger.btc - ledger.waiting_buys()) * 99 // 100:
            v.pend = ("buy", t)
            ledger.pending.append({"asset": asset, "side": "buy", "amount": spend, "t": t})
            return {"action": "buy", "pct": BUY_PCT}
        return HOLD
    if v.held and k < lo - lo * THRESHOLD_BP // BPS:
        # Breakdown: sell the whole position (pct 100 always sells it all: the
        # replay's quantity from 100% of holdings is at least the position).
        left = ledger.qty[asset] - sum(
            p["amount"] for p in ledger.pending if p["side"] == "sell" and p["asset"] == asset
        )
        if left <= 0:
            return HOLD
        v.pend = ("sell", t)
        ledger.pending.append({"asset": asset, "side": "sell", "amount": left, "t": t})
        return {"action": "sell", "pct": SELL_PCT}
    return HOLD


def main():
    """Answer every line on stdin (split on "\n" alone; an empty one too, with a hold)
    with one decision line on stdout, flushed at once, until end of input."""
    ledger = Ledger()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(decide(ledger, line), separators=(",", ":")) + "\n")
        out.flush()


main()
