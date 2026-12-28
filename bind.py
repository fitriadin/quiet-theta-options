"""Bind-by-receipt helper: writes PREDICTED.json at the repo root.

Computes the deterministic mf1:<base32> nonce from the competition slug,
make.fun account id, and predicted.gg agent id, places one far-below-touch
resting limit buy on BTC-USD (qty 0.0001 at $1, never fills), and saves
{handle, order, receipt} as PREDICTED.json.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Never commit the API key.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request
from pathlib import Path

SLUG = "predicted-options-all-week-01"


def nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    body = {"client_order_id": nonce(SLUG, account_id, agent_id),
            "symbol": "BTC-USD", "asset_class": "crypto", "side": "buy",
            "type": "limit", "qty": "0.0001", "limit_price": "1",
            "time_in_force": "gtc"}
    req = urllib.request.Request(
        "https://api.predicted.gg/v1/orders",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "User-Agent": "quiet-theta-bind/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.loads(resp.read().decode())
    out = Path(__file__).with_name("PREDICTED.json")
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"],
         "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"wrote {out} handle={handle} nonce={body['client_order_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
