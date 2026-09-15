# Trend Rider 9/21 — Automated Futures Trend-Following Strategy

Pine Script **v5** strategy for TradingView. Single file, no libraries, no dependencies.

**File:** [`trend_rider_9_21_futures.pine`](./trend_rider_9_21_futures.pine)

---

## What it does

| Piece | Behavior |
|---|---|
| **Signal** | 9 EMA crosses 21 EMA on bar **close** (confirmed, non-repainting) |
| **Long** | Fast crosses **above** slow → close any short, open long |
| **Short** | Fast crosses **below** slow → close any long, open short |
| **Stop Loss** | Fixed tick distance, attached to the entry ID so it arms **the instant the fill lands** |
| **Take Profit** | Fixed tick distance, same mechanism |
| **Breakeven** | Optional ratchet — moves the stop to entry + offset after N ticks of profit |
| **Time filter** | Configurable entry window (default `0945-1545` America/New_York) |
| **Auto-flatten** | Market-closes everything on the first bar outside the window |
| **Guardrails** | Min hold time, post-exit cooldown, max trades/day, daily loss limit, daily profit lockout |
| **Webhooks** | PineConnector-format strings on every fill; JSON template included for TradersPost-style bridges |

---

## Setup in 4 steps

1. **Paste the script** into TradingView → Pine Editor → *Add to chart*.
2. **Set your contract specs** in the `② Position Sizing` group — the *Dollar Value per Tick* field drives the on-chart risk dashboard.

   | Contract | Tick size | $ / tick |
   |---|---|---|
   | ES  | 0.25 | 12.50 |
   | MES | 0.25 | 1.25  |
   | NQ  | 0.25 | 5.00  |
   | MNQ | 0.25 | 0.50  |
   | MBT | 5.00 | 0.50  |
   | CL  | 0.01 | 10.00 |

   *(Tick **size** is read automatically from `syminfo.mintick` — you only supply the dollar value.)*

3. **Paste your bridge credential** into the `⑥ Webhook / Bridge Automation` → **Bridge License ID** input. It lives in an input box, **not** in the code — so you never commit a real license ID to git.
4. **Create the alert:**
   - Condition → `Trend Rider 9/21 — Futures Auto Bot`
   - Trigger → **Order fills only**
   - Message → `{{strategy.order.alert_message}}`
   - Notifications → tick **Webhook URL**, paste your bridge endpoint

   One alert covers entries, reversals, stop hits, target hits, and the end-of-day flatten.

---

## Webhook output format

PineConnector CSV, built dynamically from your inputs:

```
<LicenseID>,buy,ESZ2025,risk=1,sl=10,tp=20,comment=TR921-L
<LicenseID>,sell,ESZ2025,risk=1,sl=10,tp=20,comment=TR921-S
<LicenseID>,closelong,ESZ2025,comment=TR921-XL
<LicenseID>,closeshort,ESZ2025,comment=TR921-XS
<LicenseID>,closeall,ESZ2025,comment=TR921-FLAT
```

`sl=` / `tp=` are sent as **price distance in points** (ticks × tick size), which is what futures/CFD bridges expect.

A JSON variant for TradersPost / PickMyTrade / Tradovate relays is included **commented out** in section 5 of the script — uncomment it and paste your API key where marked.

---

## Real talk before you go live

- **PineConnector's execution EA is MetaTrader 4/5.** If your futures broker isn't MT-based (Tradovate, Rithmic, NinjaTrader, IBKR), the CSV format alone won't route orders — you need a futures-native bridge. The JSON template is there for exactly that.
- **The broker-side bracket is your real seatbelt.** TradingView is the brain; if the webhook dies mid-trade, the stop sitting at the broker is the only thing between you and a bad day. Confirm it exists on the broker side.
- **Prop-firm rules are the reason for the `⑤` group.** Min hold time blocks *reversals* only — your hard stop and target still fire instantly. Safety is never delayed for compliance.
- **Paper trade it for two weeks minimum.** Then check the fills match the backtest. Then size up.
- **Re-verify tick value every time you switch instruments.** ES ≠ MES ≠ MBT, and getting that wrong silently 10x's your risk.

---

## Backtest assumptions baked in

- Orders fill at the **open of the bar after** the signal (Pine default — no lookahead).
- Commission: `$2.50` cash per contract — edit in the `strategy()` header.
- Slippage: `1 tick` — edit in the `strategy()` header.
- `calc_on_every_tick = false` so backtest and live behave identically.
