import time

import httpx

URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
_cache = {"data": None, "ts": 0.0}


def load() -> list[dict]:
    if _cache["data"] is None or time.time() - _cache["ts"] > 86400:
        _cache["data"] = httpx.get(URL, timeout=60).json()
        _cache["ts"] = time.time()
    return _cache["data"]


def search(q: str, exchange: str | None = None, limit: int = 50) -> list[dict]:
    q = q.upper().strip()
    out = []
    for s in load():
        if exchange and s.get("exch_seg") != exchange:
            continue
        if q in s.get("symbol", "").upper() or q in s.get("name", "").upper():
            out.append({k: s.get(k) for k in ("token", "symbol", "name", "exch_seg", "instrumenttype")})
            if len(out) >= limit:
                break
    return out
