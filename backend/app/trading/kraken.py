"""Minimal Kraken spot REST client: just what the executor needs.

Docs: https://docs.kraken.com/api/docs/rest-api/add-order

Key setup (CLAUDE.md): create a key with only "Query Funds", "Query Open
Orders & Trades", "Query Closed Orders & Trades" and "Create & Modify
Orders". Withdrawals OFF.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse

import httpx

API_URL = "https://api.kraken.com"

# Our symbol -> (Kraken pair, base balance key, quote balance key, pair key in
# public responses). Only BTC/USD for now (plan step 7 scales to more coins).
PAIRS = {
    "BTC/USD": ("XBTUSD", "XXBT", "ZUSD", "XXBTZUSD"),
}
# Kraken's minimum order size for XBT.
MIN_BASE_QTY = {"BTC/USD": 0.00005}


class KrakenError(RuntimeError):
    pass


def sign(url_path: str, postdata: str, nonce: str, secret_b64: str) -> str:
    """Kraken API-Sign: HMAC-SHA512(path + SHA256(nonce + postdata)), base64."""
    message = url_path.encode() + hashlib.sha256((nonce + postdata).encode()).digest()
    mac = hmac.new(base64.b64decode(secret_b64), message, hashlib.sha512)
    return base64.b64encode(mac.digest()).decode()


class KrakenClient:
    def __init__(self, api_key: str, api_secret: str, timeout: float = 15.0):
        if not api_key or not api_secret:
            raise KrakenError("KRAKEN_API_KEY / KRAKEN_API_SECRET are not set")
        self._key = api_key
        self._secret = api_secret
        self._http = httpx.Client(base_url=API_URL, timeout=timeout)
        self._last_nonce = 0

    def _nonce(self) -> str:
        n = max(int(time.time() * 1000), self._last_nonce + 1)
        self._last_nonce = n
        return str(n)

    @staticmethod
    def _unwrap(resp: httpx.Response) -> dict:
        resp.raise_for_status()
        body = resp.json()
        if body.get("error"):
            raise KrakenError(", ".join(body["error"]))
        return body["result"]

    def public(self, method: str, params: dict | None = None) -> dict:
        return self._unwrap(self._http.get(f"/0/public/{method}", params=params))

    def private(self, method: str, data: dict | None = None) -> dict:
        path = f"/0/private/{method}"
        nonce = self._nonce()
        payload = {"nonce": nonce, **(data or {})}
        postdata = urllib.parse.urlencode(payload)
        headers = {
            "API-Key": self._key,
            "API-Sign": sign(path, postdata, nonce, self._secret),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        return self._unwrap(self._http.post(path, content=postdata, headers=headers))

    # --- helpers ---

    def last_price(self, symbol: str) -> float:
        pair, _, _, result_key = PAIRS[symbol]
        result = self.public("Ticker", {"pair": pair})
        ticker = result.get(result_key) or next(iter(result.values()))
        return float(ticker["c"][0])

    def balances(self, symbol: str) -> tuple[float, float]:
        """(base, quote) balances, e.g. (BTC, USD)."""
        _, base_key, quote_key, _ = PAIRS[symbol]
        result = self.private("Balance")
        return float(result.get(base_key, 0)), float(result.get(quote_key, 0))

    def market_order(self, symbol: str, side: str, qty: float, validate: bool = False) -> str | None:
        """Place a market order; returns the txid (None when validate-only)."""
        pair = PAIRS[symbol][0]
        data = {"ordertype": "market", "type": side.lower(), "pair": pair, "volume": f"{qty:.8f}"}
        if validate:
            data["validate"] = "true"
        result = self.private("AddOrder", data)
        txids = result.get("txid") or []
        return txids[0] if txids else None

    def wait_for_fill(self, txid: str, attempts: int = 10, delay: float = 1.0) -> dict:
        """Poll until the order closes. Returns {vol_exec, price, fee, status}."""
        info: dict = {}
        for _ in range(attempts):
            info = self.private("QueryOrders", {"txid": txid, "trades": "false"}).get(txid, {})
            if info.get("status") in ("closed", "canceled", "expired"):
                break
            time.sleep(delay)
        return {
            "status": info.get("status", "unknown"),
            "vol_exec": float(info.get("vol_exec") or 0),
            "price": float(info.get("price") or 0),
            "fee": float(info.get("fee") or 0),
        }
