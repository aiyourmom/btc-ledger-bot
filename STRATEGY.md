# STRATEGY.md — BTC Ledger bot

## The idea in one paragraph

For each of ETH, SOL and RAY quoted in BTC, buy 33% of total holdings when the close
breaks 1.00% above the highest close of the previous 16 fifteen-minute candles, and
sell the whole position when the close breaks 1.00% below the lowest close of the
previous 16 candles. Otherwise hold — stay in BTC, the numeraire, which cannot draw
down. No randomness, no clock, no network: the same candle lines always give the same
decisions, so the two graded executions agree exactly.

## Why a breakout, and why these numbers

The practice window (1–4 Dec 2026, 288 fifteen-minute steps) has two regimes: about
54 hours of flat chop, in which all three ratios wander within roughly ±1%, followed
by one sharp 12-hour rise (+4% to +9% per asset) as BTC fell against them. The kit's
naive 1-candle momentum baseline follows every candle's direction and is destroyed by
that chop: 440 trades, 0.23 BTC of fees, score 0.62. A 16-step breakout with a 1%
threshold ignores the chop (no signal fires), enters the rise within a few candles,
and never sells into it. The parameters sit on a wide plateau, not a knife edge:
lookbacks 8–16 and thresholds 80–120bp all give the same three trades and scores
1.052–1.056 on the practice window; 150bp is too strict (it misses the rise) and
shorter/faster rules churn in the chop.

## What it scores, measured on the practice window

Measured with a local replay that reproduces the official engine exactly (verified
byte-for-byte against `grade-local` on the momentum baseline: score 620892344722,
final 787967223127, drawdown 212032 millionths, 440 trades — identical integers):

| case | score (pBTC) | final BTC | worst drawdown | trades |
| --- | --- | --- | --- | --- |
| practice window 1–4 Dec | 1,056,317,994,398 | 1.0773 | 1.95% | 3 |
| mirror of the practice window (every return negated: a down regime) | 1,000,000,000,000 | 1.0000 | 0% | 0 |
| synthetic up-then-down (the rise followed by its mirror) | 930,907,528,681 | 0.9675 | 3.78% | 2 |
| buy-and-hold 33% each, for reference | 1,054,376,000,000 | 1.0809 | 2.45% | 3 |
| hold (no trades: no prize) | 1,000,000,000,000 | 1.0000 | 0% | 0 |
| momentum baseline (kit) | 620,892,344,722 | 0.7880 | 21.20% | 440 |

The mirror and up-then-down cases are the point: in a falling market this bot makes
no trade (score 1.0000, exactly the hold) instead of losing 18% like buy-and-hold,
and when a rise reverses, the symmetric exit sells early and caps the drawdown at
3.78% where buy-and-hold suffers 17.91%. The score is final BTC times one minus the
worst drawdown, so avoiding drawdowns is worth as much as chasing gains.

## How it decides, step by step

Per asset it keeps the closes seen so far, whether a position is held, and the order
decided on its last line that has not resolved yet. It also keeps a full replica of
the replay's ledger — BTC balance, each position's quantity, each asset's latest
close, orders waiting to fill — using the same integer arithmetic as the rules (no
float anywhere), so it knows what a trade will cost before it decides one.

- On a line, it first resolves the asset's pending order: the order filled at this
  candle's open only when the line closes exactly one step after the line the order
  was decided on; a later line means the asset had no candle at the next step, so
  the order was rejected and nothing changed.
- Entry: not holding, and the close is more than 1% above the highest close of the
  previous 16 candles → buy 33% of total holdings, provided the BTC balance covers
  the spend less the buys already waiting to fill (with 1% headroom, so the replay
  never rejects a buy the bot counted on).
- Exit: holding, and the close is more than 1% below the lowest close of the
  previous 16 candles → sell 100% (a 100% sell always sells the whole position: the
  replay's quantity from 100% of holdings is at least the position).
- Anything else, and any line it cannot read: hold.

Orders fill at the next candle's open with the 0.3% fee, exactly as the rules say,
so a signal read from a close is executed one candle later; the 1% threshold is what
keeps that lag from eating the edge. The bot never trades on the last step's line
differently from any other — an order decided there is rejected by the replay and
costs nothing.

## What it does not do

No leverage, no shorting (the rules have none), no cross-asset hedging, no
volatility targeting, no parameter fitting beyond the plateau above. It does not read
the clock, the date, or anything outside the candle lines it is sent.
