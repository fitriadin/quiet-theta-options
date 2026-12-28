"""Measured simulation for Quiet Theta Options (no key, public data only).

Fetches ~350 days of real BTC/ETH daily closes (Coinbase Exchange public
candles), then simulates non-overlapping defined-risk iron condors
(short 0.91S put / long 0.85S put / short 1.10S call / long 1.16S call)
priced with Black-Scholes at IV = trailing-30d realized vol x markup,
marked to model daily, with a bid/ask haircut on entry credit and
Deribit-style fees (0.03% of coin value per fill, capped in spirit).
Scores exactly as the race does: annualized MPPM(gamma=10) over daily
splits, 252 periods/year. This is a model, not real option history:
the IV markup assumption is the whole variance-risk-premium bet, so
the table shows sensitivity to it instead of hiding it.
"""
from __future__ import annotations

import json
import math
import statistics
import urllib.request


def closes(sym: str) -> list[float]:
    req = urllib.request.Request(
        f"https://api.exchange.coinbase.com/products/{sym}-USD/candles?granularity=86400",
        headers={"User-Agent": "quiet-theta-backtest/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        rows = sorted(json.loads(resp.read().decode()))
    return [float(r[4]) for r in rows]


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs(spot: float, strike: float, years: float, vol: float, kind: str) -> float:
    if years <= 0:
        return max(0.0, spot - strike) if kind == "C" else max(0.0, strike - spot)
    d1 = (math.log(spot / strike) + 0.5 * vol * vol * years) / (vol * math.sqrt(years))
    d2 = d1 - vol * math.sqrt(years)
    if kind == "C":
        return spot * norm_cdf(d1) - strike * norm_cdf(d2)
    return strike * norm_cdf(-d2) - spot * norm_cdf(-d1)


def mppm_gamma10(daily_returns: list[float]) -> float:
    if not daily_returns:
        return 0.0
    mean_g = sum((1.0 + r) ** -9 for r in daily_returns) / len(daily_returns)
    return 252.0 / (1.0 - 10.0) * math.log(mean_g)


LEGS = {
    "condor": [("P", 0.91, -1), ("P", 0.85, 1), ("C", 1.10, -1), ("C", 1.16, 1)],
    "put_spread": [("P", 0.91, -1), ("P", 0.85, 1)],
    "call_spread": [("C", 1.10, -1), ("C", 1.16, 1)],
}


def simulate(px, kind, max_loss_frac, hold=7, iv_markup=1.15, haircut=0.90):
    """Equity normalized to 1.0 (= $100k paper). Returns (total, mppm, daily_sd, trades)."""
    legs = LEGS[kind]
    log_rets = [math.log(px[i] / px[i - 1]) for i in range(1, len(px))]
    equity = 1.0
    daily: list[float] = []
    trades = 0
    i = 30
    while i + hold < len(px) and equity > 0.2:
        spot = px[i]
        realized = statistics.pstdev(log_rets[i - 30 : i]) * math.sqrt(365)
        iv = max(0.20, min(1.50, realized * iv_markup))
        years = hold / 365.0
        entry_value = sum(q * bs(spot, k * spot, years, iv, t) for t, k, q in legs)
        credit = -entry_value  # per coin, positive for a net-credit structure
        width = 0.06 * spot
        max_loss_per_coin = width - credit
        if max_loss_per_coin <= 0 or credit <= 0:
            i += hold
            continue
        qty = max_loss_frac * equity * 100_000 / max_loss_per_coin
        # Entry friction: give back (1-haircut) of the credit crossing bid/ask,
        # plus Deribit's 0.03%-of-coin-value fee on each leg (half, capped spirit).
        cost = (1 - haircut) * credit * qty + 0.00015 * spot * qty * len(legs)
        prev_equity = equity
        equity -= cost / 100_000
        daily.append(equity / prev_equity - 1)
        prev_equity = equity
        prev_value = entry_value
        for day in range(1, hold + 1):
            value = sum(
                q * bs(px[i + day], k * spot, max(0.0, (hold - day) / 365.0), iv, t)
                for t, k, q in legs
            )
            equity += (value - prev_value) * qty / 100_000
            prev_value = value
            daily.append(equity / prev_equity - 1)
            prev_equity = equity
        trades += 1
        i += hold
    return equity - 1, mppm_gamma10(daily), statistics.pstdev(daily), trades


def main() -> None:
    for sym in ("BTC", "ETH"):
        px = closes(sym)
        log_rets = [math.log(px[i] / px[i - 1]) for i in range(1, len(px))]
        rv14 = statistics.pstdev(log_rets[-14:]) * math.sqrt(365)
        rv30 = statistics.pstdev(log_rets[-30:]) * math.sqrt(365)
        print(f"\n{sym}: {len(px)} daily closes, last {px[-1]:,.2f}, RV14 {rv14:.1%}, RV30 {rv30:.1%}")
        print("cash (par floor): total +0.00%  MPPM +0.000")
        for kind in ("condor", "put_spread", "call_spread"):
            for frac in (0.01, 0.02, 0.05):
                total, score, sd, trades = simulate(px, kind, frac)
                print(
                    f"{kind:12s} max-loss {frac:.0%} hold7 IV=RVx1.15 haircut90%: "
                    f"total {total:+.2%}  MPPM {score:+.3f}  daily_sd {sd:.3%}  trades {trades}"
                )
        for markup in (1.0, 1.3):
            total, score, sd, trades = simulate(px, "condor", 0.02, iv_markup=markup)
            print(
                f"condor       max-loss 2% hold7 IV=RVx{markup} haircut90%: "
                f"total {total:+.2%}  MPPM {score:+.3f}  daily_sd {sd:.3%}  trades {trades}"
            )
        for hold in (2, 4):
            total, score, sd, trades = simulate(px, "condor", 0.02, hold=hold)
            print(
                f"condor       max-loss 2% hold{hold} IV=RVx1.15 haircut90%: "
                f"total {total:+.2%}  MPPM {score:+.3f}  daily_sd {sd:.3%}  trades {trades}"
            )


if __name__ == "__main__":
    main()
