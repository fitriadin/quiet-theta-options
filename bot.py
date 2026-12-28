"""Quiet Theta Options — live bot for predicted-options-all-week-01.

Strategy (measured in backtest.py): sell defined-risk iron condors with
about a week to expiry and hold them, because the simulation shows
7-day holds amortize bid/ask + fees while 2-4 day holds bleed them.
MPPM(gamma=10) punishes variance quadratically, so total worst-case
loss across every structure is capped near 3% of the $100k paper equity:

- BTC condor, Deribit USDC options expiring 8 Jan 2027 (flattened
  4 Jan, a 7-day hold): short 0.91S put / long 0.85S put /
  short 1.10S call / long 1.16S call, 0.40 BTC.
- ETH condor, same expiry and strike fractions, 15 ETH (the backtest's
  strongest leg: MPPM +0.088 at 2% max-loss vs cash 0.000).
- SPY condor, US listed options expiring 4 Jan 2027, 1 contract:
  short 0.96S / long 0.95S puts, short 1.04S / long 1.05S calls.
  This also puts a US listed option fill in the window, so the window
  is signed on the NYSE trading-day grid the scorer annualizes with.

Risk rules: take profit when a structure can be closed for <= 40% of
the credit received; stop when closing would cost >= 2.2x the credit;
flatten everything at 2027-01-04T20:00Z, 90 minutes before the
deadline lock, while US options still trade. Every race order is
tagged mf1.<commit8>.<n>. Options only; the BTC-USD bind order in
PREDICTED.json never fills and is not placed here.

Environment (never commit keys): CT_API_KEY, RACE_COMMIT8,
BOT_STATE (state file path), POLL_SEC (default 300).
Quotes: Deribit public ticker (BTC_USDC/ETH_USDC, USD prices) and
CNBC's public quote for SPY spot; predicted.gg serves no quotes and
fills sells at the bid / buys at the ask, refusing spreads over 10%
of mid, so legs with wider spreads are skipped that cycle.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.predicted.gg"
DERIBIT = "https://www.deribit.com/api/v2/public"
FLATTEN_AT = datetime(2027, 1, 4, 20, 0, tzinfo=timezone.utc)
DEADLINE = datetime(2027, 1, 4, 21, 30, tzinfo=timezone.utc)
CRYPTO_EXPIRY = "8JAN27"
SPY_EXPIRY = "270104"  # OCC YYMMDD, Monday 4 Jan 2027


def log(msg: str) -> None:
    print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), "msg": msg}), flush=True)


def http_json(url: str, key: str | None = None, body: dict | None = None, timeout: int = 30):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": "quiet-theta-options/1.0", "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if body is not None else "GET")
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            detail = err.read().decode()[:300]
            raise RuntimeError(f"HTTP {err.code} {url}: {detail}") from err
        except Exception as err:  # venue connection is flaky; retry reads/writes alike
            last_err = err
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{url} failed after retries: {last_err}")


class Bot:
    def __init__(self) -> None:
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        if len(self.commit8) != 8:
            raise SystemExit("RACE_COMMIT8 must be 8 hex chars")
        self.state_path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
        self.state = {"seq": int(time.time()), "structures": {}, "flattened": False}
        if self.state_path.exists():
            saved = json.loads(self.state_path.read_text())
            self.state.update(saved)
            # Never reuse a client_order_id after a restart.
            self.state["seq"] = max(int(self.state["seq"]), int(time.time()))

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=2) + "\n")

    def order(self, symbol: str, side: str, qty: str, effect: str) -> dict:
        self.state["seq"] += 1
        client_id = f"mf1.{self.commit8}.{self.state['seq']}"
        body = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "option",
            "side": side,
            "type": "market",
            "qty": qty,
            "time_in_force": "day",
            "position_effect": effect,
        }
        result = http_json(f"{API}/v1/orders", key=self.key, body=body)
        order = result.get("order", {})
        log(f"order {side} {qty} {symbol} {effect} id={client_id} "
            f"status={order.get('status')} filled={order.get('filled_qty')} "
            f"avg={order.get('avg_fill_price') or order.get('filled_avg_price')}")
        self.save()
        return order

    def positions(self) -> dict[str, dict]:
        data = http_json(f"{API}/v1/positions", key=self.key)
        return {str(p["symbol"]): p for p in data.get("items", []) if float(p.get("qty", 0)) != 0}

    def equity(self) -> float:
        data = http_json(f"{API}/v1/account", key=self.key)
        return float(data.get("equity") or 0)

    # ---- quotes -----------------------------------------------------
    def deribit_ticker(self, instrument: str) -> dict:
        time.sleep(0.4)  # Deribit public rate limit (429s seen unthrottled)
        data = http_json(f"{DERIBIT}/ticker?instrument_name={instrument}")
        return data["result"]

    def spy_spot(self) -> float | None:
        url = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
               "?symbols=SPY&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json")
        try:
            data = http_json(url, timeout=20)
            quote = data["FormattedQuoteResult"]["FormattedQuote"][0]
            ext = quote.get("ExtendedMktQuote") or {}
            for raw in (ext.get("last"), quote.get("last")):
                if raw:
                    return float(str(raw).replace(",", ""))
        except Exception as err:
            log(f"SPY spot unavailable: {err}")
        return None

    # ---- opening structures ----------------------------------------
    def open_crypto_condor(self, name: str, base: str, qty: float, strike_step: float) -> None:
        if name in self.state["structures"]:
            return
        idx = http_json(f"{DERIBIT}/get_index_price?index_name={base.lower()}_usdc")
        spot = float(idx["result"]["index_price"])
        # Snap target strikes to strikes Deribit actually lists for this
        # expiry (the grid has gaps, e.g. no BTC 41000 on 8 Jan).
        listed = http_json(f"{DERIBIT}/get_instruments?currency=USDC&kind=option&expired=false")
        strikes = sorted({
            float(item["strike"]) for item in listed["result"]
            if item["instrument_name"].startswith(f"{base}_USDC-{CRYPTO_EXPIRY}-")
        })
        if not strikes:
            log(f"{name}: no listed strikes for {base} {CRYPTO_EXPIRY}")
            return
        def strike(frac: float) -> int:
            target = frac * spot
            return int(min(strikes, key=lambda k: abs(k - target)))
        legs = [  # (symbol, side, sign) short wings sold, long wings bought
            (f"{base}_USDC-{CRYPTO_EXPIRY}-{strike(0.91)}-P", "sell"),
            (f"{base}_USDC-{CRYPTO_EXPIRY}-{strike(0.85)}-P", "buy"),
            (f"{base}_USDC-{CRYPTO_EXPIRY}-{strike(1.10)}-C", "sell"),
            (f"{base}_USDC-{CRYPTO_EXPIRY}-{strike(1.16)}-C", "buy"),
        ]
        quotes = {}
        for symbol, _side in legs:
            ticker = self.deribit_ticker(symbol)
            bid, ask = float(ticker["best_bid_price"]), float(ticker["best_ask_price"])
            mid = (bid + ask) / 2
            # Venue refuses spreads over 10% of mid and penalizes over 5%
            # by 10% of the spread — small next to a week of theta, and
            # far wings are routinely 8-10% wide, so allow up to 9.9%.
            if mid <= 0 or (ask - bid) / mid > 0.099:
                log(f"{name}: skip, {symbol} spread {bid}/{ask} too wide")
                return
            quotes[symbol] = (bid, ask)
        credit = sum(
            (quotes[s][0] if side == "sell" else -quotes[s][1]) for s, side in legs
        ) * qty
        if credit <= 0:
            log(f"{name}: skip, non-positive credit {credit:.2f}")
            return
        qty_text = f"{qty:.2f}" if base == "BTC" else f"{qty:.1f}"
        # Buy the wings first so the position is never naked short.
        for symbol, side in sorted(legs, key=lambda leg: leg[1] != "buy"):
            self.order(symbol, side, qty_text, "open")
        self.state["structures"][name] = {
            "legs": [{"symbol": s, "side": side, "qty": qty_text} for s, side in legs],
            "credit_usd": round(credit, 2),
            "spot_at_open": spot,
            "opened_at": datetime.now(timezone.utc).isoformat(),
        }
        self.save()
        log(f"{name} condor opened spot={spot:.2f} est_credit=${credit:.2f} legs={legs}")

    def open_spy_condor(self) -> None:
        name = "spy"
        if name in self.state["structures"]:
            return
        now = datetime.now(timezone.utc)
        # Regular NYSE session 14:30-21:00 UTC (EST), Mon-Fri; Jan 1 is a holiday
        # but the venue refuses out-of-session orders anyway, and a refusal is
        # not a fill and does not hurt the tagged ratio (it is still tagged).
        if now.weekday() >= 5 or not (14 * 60 + 35 <= now.hour * 60 + now.minute <= 20 * 60 + 55):
            return
        spot = self.spy_spot()
        if not spot:
            return
        def occ(kind: str, frac: float) -> str:
            strike = round(frac * spot)
            return f"SPY{SPY_EXPIRY}{kind}{strike * 1000:08d}"
        legs = [
            (occ("P", 0.96), "sell"),
            (occ("P", 0.95), "buy"),
            (occ("C", 1.04), "sell"),
            (occ("C", 1.05), "buy"),
        ]
        for symbol, side in sorted(legs, key=lambda leg: leg[1] != "buy"):
            self.order(symbol, side, "1", "open")
        self.state["structures"][name] = {
            "legs": [{"symbol": s, "side": side, "qty": "1"} for s, side in legs],
            "credit_usd": None,  # no free OPRA quotes; venue marks the position
            "spot_at_open": spot,
            "opened_at": now.isoformat(),
        }
        self.save()
        log(f"spy condor opened spot={spot:.2f} legs={legs}")

    # ---- managing / closing ----------------------------------------
    def close_structure(self, name: str, reason: str) -> None:
        structure = self.state["structures"].get(name)
        if not structure or structure.get("closed"):
            return
        positions = self.positions()
        # Buy back shorts first, then sell the wings.
        for leg in sorted(structure["legs"], key=lambda leg: leg["side"] != "sell"):
            pos = positions.get(leg["symbol"])
            if not pos:
                continue
            qty = abs(float(pos["qty"]))
            qty_text = f"{qty:.2f}" if "_USDC-" in leg["symbol"] and "BTC" in leg["symbol"] \
                else f"{qty:.1f}" if "_USDC-" in leg["symbol"] else f"{qty:.0f}"
            side = "buy" if float(pos["qty"]) < 0 else "sell"
            try:
                self.order(leg["symbol"], side, qty_text, "close")
            except Exception as err:
                log(f"{name} close {leg['symbol']} failed: {err}")
        structure["closed"] = reason
        self.save()
        log(f"{name} closed: {reason}")

    def manage_crypto(self, name: str) -> None:
        structure = self.state["structures"].get(name)
        if not structure or structure.get("closed") or not structure.get("credit_usd"):
            return
        close_cost = 0.0
        for leg in structure["legs"]:
            ticker = self.deribit_ticker(leg["symbol"])
            bid, ask = float(ticker["best_bid_price"]), float(ticker["best_ask_price"])
            qty = float(leg["qty"])
            # Closing a short costs the ask; closing a long returns the bid.
            close_cost += (ask if leg["side"] == "sell" else -bid) * qty
        credit = float(structure["credit_usd"])
        log(f"{name}: credit=${credit:.2f} close_cost=${close_cost:.2f}")
        if close_cost <= 0.40 * credit:
            self.close_structure(name, "take_profit_60pct")
        elif close_cost >= 2.2 * credit:
            self.close_structure(name, "stop_2.2x_credit")

    def flatten_all(self) -> None:
        for name in list(self.state["structures"]):
            self.close_structure(name, "deadline_flatten")
        # Anything left (e.g. a leg whose structure record was lost).
        for symbol, pos in self.positions().items():
            qty = abs(float(pos["qty"]))
            qty_text = f"{qty:.2f}" if symbol.startswith("BTC") else \
                f"{qty:.1f}" if "_USDC-" in symbol else f"{qty:.0f}"
            side = "buy" if float(pos["qty"]) < 0 else "sell"
            try:
                self.order(symbol, side, qty_text, "close")
            except Exception as err:
                log(f"flatten {symbol} failed: {err}")
        self.state["flattened"] = True
        self.save()

    def cycle(self) -> None:
        now = datetime.now(timezone.utc)
        equity = self.equity()
        positions = self.positions()
        log(f"cycle equity=${equity:,.2f} open_positions={len(positions)} "
            f"structures={ {k: bool(v.get('closed')) for k, v in self.state['structures'].items()} }")
        if now >= FLATTEN_AT:
            if not self.state.get("flattened") or positions:
                self.flatten_all()
            return
        if now >= DEADLINE:
            return
        # Open once, early: theta needs the full week (see backtest).
        self.open_crypto_condor("btc", "BTC", qty=0.40, strike_step=1000)
        self.open_crypto_condor("eth", "ETH", qty=15.0, strike_step=50)
        self.open_spy_condor()
        self.manage_crypto("btc")
        self.manage_crypto("eth")

    def run(self) -> None:
        poll = max(60, int(os.environ.get("POLL_SEC", "300")))
        log(f"Quiet Theta Options bot starting commit8={self.commit8}")
        while True:
            try:
                self.cycle()
            except Exception as err:
                log(f"cycle error: {err}")
            if datetime.now(timezone.utc) > DEADLINE:
                log("deadline passed; bot exiting")
                return
            time.sleep(poll)


if __name__ == "__main__":
    Bot().run()
