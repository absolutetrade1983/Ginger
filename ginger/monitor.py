"""Background process. Page band ho to bhi trades monitor karta hai.

Chalane ka tarika (project ka parent folder se):
    python -m ginger.monitor
"""
import logging
import time

from ginger import signal_engine, state
from ginger.config import MARKETS, MONITOR_SECONDS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("monitor")


def main() -> None:
    state.init_db()
    log.info("Monitor shuru. Har %s sec check hoga.", MONITOR_SECONDS)
    while True:
        for market in MARKETS:
            try:
                res = signal_engine.step(market)
                log.info("%s: %s", market, res)
            except Exception:
                log.exception("%s step fail hua", market)
        time.sleep(MONITOR_SECONDS)


if __name__ == "__main__":
    main()
