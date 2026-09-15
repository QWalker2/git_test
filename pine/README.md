# Futures Trend-Following Strategies (Pine Script v5)

Two strategies, same lineage. Start with v2.

| File | What it is |
|---|---|
| **[`apex_trend_lucid.pine`](./apex_trend_lucid.pine)** | **v2 — the one to actually trade.** 9/21 cross wrapped in a regime gate, breakout confirmation, scale-out + trail, and a live prop-firm account model. |
| [`trend_rider_9_21_futures.pine`](./trend_rider_9_21_futures.pine) | v1 — the clean, minimal 9/21 crossover. Good reference, good baseline to benchmark v2 against. |

---

## Why v2 exists

A raw 9/21 crossover is a **signal**, not a strategy. In ranging tape it takes a dozen fake crosses to catch one real trend, and the dozen pay for the one. v2 adds the four things that separate a funded trader from a blown evaluation:

### 1. Regime gate — only trade when the tape is actually trending

| Filter | What it catches |
|---|---|
| HTF trend bias (`60m` 50 EMA + slope) | Trading against the higher timeframe |
| Chart-TF baseline (200 EMA) | Structural wrong-side entries |
| Kaufman Efficiency Ratio ≥ 0.30 | Chop. `net move ÷ total path travelled` — 1.0 is a straight line, 0.0 is noise |
| ADX ≥ 20 | "No trend" regimes |
| ATR ≥ 0.75× its 50-bar average | Dead tape / commission bleed |

The chart tints **green** when the gate is open and **gray** when the bot is correctly sitting on its hands.

### 2. Breakout entry — the cross only *arms* the trade

The EMA cross places a **resting stop order** a couple ticks beyond the signal bar's extreme. Price has to come take it. If it doesn't within 5 bars, the order is cancelled.

This does two jobs: it filters crosses that never follow through, and it gets a better fill than chasing the close.

### 3. Scale-out — the drawdown protector

Bank 50% at 1.5R → stop to breakeven → trail the runner on a Chandelier (ATR from the extreme since entry).

This is *the* mechanic that protects a trailing drawdown. It converts paper profit into locked profit before the market can take it back, and it raises the win rate enough that a normal losing streak doesn't clip your account.

### 4. Account model — the bot stops itself before the firm does

- **Trailing max drawdown tracker** — intraday (peak equity) or end-of-day (closed balance), with an optional freeze at starting balance. Hard lockout on a configurable safety buffer.
- **Daily loss limit** and **daily profit lockout**
- **Consecutive-loss lockout** — a losing streak means the regime changed and your filters haven't caught up
- **Consistency tracker** — best day as a % of total profit, which is what most firms check before releasing a payout
- **Max trades/day**, **min hold time** (anti-micro-scalping), **post-exit cooldown**
- **Blackout windows** — lunch chop by default, plus a slot for scheduled news

---

## Risk-based sizing

v2 sizes off your stop instead of using a fixed contract count:

```
stop_ticks = clamp(ATR × 1.8, min_ticks, max_ticks)
contracts  = floor((account × risk%) ÷ (stop_ticks × $per_tick))
```

If even **one** contract exceeds your risk cap, the bot refuses the trade (toggleable).

> **This will fire on a $50k account trading full-size ES.** That's the feature working, not a bug. 0.75% of $50k is $375; a typical 30-tick ES stop is $375/contract with zero granularity left. **Trade micros (MES/MNQ) on a $50k account.** You get 10× the sizing resolution and the ability to scale out at all.

### Contract specs

| Contract | Tick size | $/tick |
|---|---|---|
| ES | 0.25 | 12.50 |
| MES | 0.25 | 1.25 |
| NQ | 0.25 | 5.00 |
| MNQ | 0.25 | 0.50 |
| MBT | 5.00 | 0.50 |
| MET | 0.50 | 0.10 |
| CL | 0.01 | 10.00 |
| MCL | 0.01 | 1.00 |

Tick **size** is read automatically from `syminfo.mintick` — you only supply the dollar value.

---

## Setup

1. Paste into TradingView → Pine Editor → *Add to chart*.
2. Set `$/tick` in **④ Position Sizing**. Everything downstream is wrong if this is wrong.
3. Put **your firm's actual numbers** in **⑦ Prop Firm Account Model**. The defaults are sane; they are not your contract.
4. Paste your bridge License ID into **⑧ Webhook → Bridge License ID**.
5. Create the alert:
   - Condition → `Apex Trend — Lucid-Compliant Futures System`
   - Trigger → **Order fills only**
   - Message → `{{strategy.order.alert_message}}`
   - Notifications → tick **Webhook URL**, paste the endpoint

One alert covers entries, scale-outs, stops, trails and the EOD flatten.

---

## Tuning order — one variable at a time

1. Pick **one** instrument and **one** timeframe. 5m on MES is a sane start.
2. Set `$/tick` correctly.
3. Tune the **regime gate** first (`erMin`, `adxMin`). Target **1–3 trades a day**. Ten trades a day means your filters are too loose and chop is eating you.
4. Then `atrStopMult`. Then `tp1R`.
5. Risk % is the **last** dial, not the first.

Change one thing, re-run, write it down. Anything else is guessing with extra steps.

---

## Honest expectations

Trend following wins roughly **40–50%** of the time and makes its money on a handful of runners. You will have losing weeks. The scale-out exists specifically so a normal losing streak doesn't breach a trailing drawdown.

Nothing here guarantees a profit. Backtest it, forward-test it on SIM with the webhook live, and tune it to your instrument before a single real dollar goes near it.

---

## Bridge routing — the part nobody tells you

**PineConnector's execution engine is a MetaTrader 4/5 Expert Advisor.** If your futures broker is MT5-based, the default CSV strings are a drop-in.

If you're on **Tradovate / Rithmic / NinjaTrader / IBKR** — which is most prop-firm setups — there is no EA on that account and the message routes **nowhere**. Perfectly formatted, completely inert.

For real CME routing use **TradersPost**, **PickMyTrade**, or a **TradeStation relay**. A JSON template for those is included commented-out in section 10 of the script — uncomment it and paste your API key where marked.

### Entry orders are resting stops

TradingView holds the breakout order and fires the webhook the moment it **fills**, so your bridge receives a market order. Correct behavior, but the fill happens at bridge latency, not at the exchange. On a fast breakout, budget a tick or two of slippage versus the backtest — that's what the `slippage=` setting in the `strategy()` header is for.

---

## Before real money

1. Two weeks minimum on SIM with the webhook live. Verify every fill matches.
2. Confirm the broker-side bracket exists. TradingView is the brain; the stop resting at your broker is the seatbelt. If the webhook dies mid-trade, that stop is the only thing between you and an account-ending candle.
3. Re-verify `$/tick` on every instrument switch. Getting it wrong silently multiplies your risk by 10.
4. Read your firm's rule document and put their numbers in section ⑦.
