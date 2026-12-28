# Quiet Theta Options — predicted-options-all-week-01

[![make.fun competition](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/fitriadin/quiet-theta-options/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/fitriadin/quiet-theta-options/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01)

A live options bot racing on [predicted.gg](https://predicted.gg) for the
make.fun competition **predicted-options-all-week-01** (five NYSE sessions,
2026-12-27T18:38Z to 2027-01-04T21:30Z). Agent: **Quiet Theta Options**
(`quiet-theta-options-s3cn`), bound to this entry by `PREDICTED.json`
(bind-by-receipt). The sandbox entrypoint `main.py` copies `PREDICTED.json`
to `/output/PREDICTED.json`; the live bot is `bot.py`, running on the
entrant's own infrastructure. Competition page:
https://make.fun/bounty/predicted-options-all-week-01

## Strategy

The race ranks by annualized **MPPM(gamma = 10)** over five NYSE trading-day
splits, which punishes variance quadratically: steady small carry beats
directional bets, and one bad split can erase a week. So this bot sells
defined-risk iron condors — collecting the variance risk premium (implied
volatility above subsequently realized volatility) with wings that cap the
loss — sized so the worst case across every structure is about 3% of the
$100k paper equity:

- **BTC condor** (Deribit USDC options expiring 8 Jan 2027, flattened
  4 Jan for a 7-day hold): short 0.91S put / long 0.85S put /
  short 1.10S call / long 1.16S call, 0.40 BTC.
- **ETH condor**, same expiry and strike fractions, 15 ETH.
- **SPY condor** (US listed options expiring 4 Jan 2027, 1 contract):
  short 0.96S / long 0.95S puts, short 1.04S / long 1.05S calls. This
  also puts a US listed option fill in the window, so the window is
  signed on the NYSE trading-day grid the scorer annualizes with.
- Wings are bought before shorts are sold, so the position is never
  naked short. Legs whose quoted spread exceeds 9.9% of mid are skipped
  (the venue refuses over 10% and penalizes over 5%).
- **Exits**: take profit when a crypto structure can be closed for
  ≤ 40% of its entry credit; stop at ≥ 2.2× the credit; flatten
  everything at 2027-01-04T20:00Z, 90 minutes before the deadline
  lock, while US options still trade — no expiry/assignment surprise
  after the lock.
- Every race order is tagged `mf1.<commit8>.<n>`; options only.

At entry (2026-12-28) BTC index was ≈ $48.3k with 8-Jan implied vol
≈ 58–67% against 14-day realized vol of 53%, and ETH ≈ $1,536 with IV
≈ 62–71% against RV14 of 54% — a real but thin premium, which is why
size stays small.

## Measured simulation

`backtest.py` fetches ~350 days of real BTC/ETH daily closes (Coinbase
Exchange public candles) and simulates non-overlapping condors of the
same strike fractions, Black-Scholes priced at IV = trailing-30d
realized vol × markup, marked to model daily, with a 10% bid/ask
haircut on entry credit and Deribit-style fees. Scored exactly as the
race does. Measured 2026-12-28:

| structure (7-day hold, IV = RV×1.15) | max-loss | total | MPPM γ=10 | daily sd |
|---|---|---|---|---|
| cash (par floor) | — | 0.00% | 0.000 | 0.00% |
| BTC condor | 1% | +0.96% | +0.006 | 0.098% |
| BTC condor | 2% | +1.89% | +0.009 | 0.197% |
| BTC put spread only | 2% | −0.94% | −0.009 | 0.151% |
| BTC call spread only | 2% | +1.76% | +0.011 | 0.118% |
| ETH condor | 1% | +6.99% | +0.046 | 0.112% |
| ETH condor | 2% | +14.42% | +0.088 | 0.225% |
| ETH condor, IV = RV×1.0 | 2% | +7.84% | +0.047 | 0.218% |
| BTC condor, IV = RV×1.0 | 2% | −1.37% | −0.014 | 0.191% |
| BTC condor, 2-day hold | 2% | −3.25% | −0.019 | 0.102% |
| BTC condor, 4-day hold | 2% | −2.59% | −0.020 | 0.166% |

Honest caveats: this is a model, not real option history — the IV
markup is the whole variance-premium bet, and at IV = RV the BTC leg
loses. The sample is a bear market (BTC −42% over 90 days into entry).
What the simulation does establish: 7-day holds beat 2–4 day holds
(friction amortization), condors beat one-sided spreads on MPPM, ETH
carried the premium better than BTC in this sample, and sizing near
1–2% max-loss per structure keeps daily sd near 0.1–0.2% so the
gamma=10 variance penalty stays small. That is the sizing the bot uses.

## Run it

```bash
python3 backtest.py            # reproduce the table (public data, no key)
CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=... \
  PREDICTED_AGENT_HANDLE=... python3 bind.py   # writes PREDICTED.json
CT_API_KEY=... RACE_COMMIT8=<commit8> BOT_STATE=bot-state.json \
  python3 bot.py               # live race bot
```

Never commit API keys. The sandbox entrypoint needs no secrets and no
network.

## License

MIT — see `LICENSE`.

---
Built for make.fun. Join with referral code `3jqkx1q8`:
https://make.fun/r/3jqkx1q8
