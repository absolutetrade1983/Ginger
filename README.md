# GINGER AI (Streamlit)

Nifty options (Twelve Data spot + Fyers option premium) aur Crude Oil MCX (Fyers) ke liye signal app. Stocks tab ke liye Angel One login.

## Setup logic
- **Trend filter:** EMA 20/50 ki direction + ADX(14) >= 20. ADX 20 se kam ho to market sideways maana jayega aur trade nahi banega.
- **Trigger (price action):** Trend ki direction mein bullish/bearish engulfing ya pin bar (hammer/shooting star) closed candle par.
- **Risk:** SL signal candle ke low/high par, target risk ka 2 guna (1:2).
- **Nifty options:** BUY signal par ATM CE, SELL signal par ATM PE (Fyers LTP par entry).
- **Exit:** SL ya target hit, signal flip, ya market band hone par.
- Ek market ke din mein kitne bhi trades ban sakte hain. Har trade ka created time save hota hai (`data/state.json`).

Setup code: `setup.py`. Option strike/expiry: `options.py`. Purane strategies (`strategies.py`) abhi decision mein use nahi hote.

## Local chalana
1. `pip install -r requirements.txt`
2. `.streamlit/secrets.toml.example` ko `.streamlit/secrets.toml` naam se copy karke keys bharein.
3. `streamlit run app.py`
4. Tests: `pytest`

## Streamlit Community Cloud par deploy
1. Ye project GitHub par push karein (`.streamlit/secrets.toml` aur `.env` push na karein).
2. share.streamlit.io par jaayein, **New app** > repo select karein.
3. Main file path: `app.py`
4. **Advanced settings > Secrets** mein `secrets.toml.example` ki values paste karein.
5. Deploy karein. App ka URL mil jaayega, jaise `https://ginger-ai-xyz.streamlit.app/`.
6. App settings > Sharing mein **Only specific people** rakhein, taaki public na ho.

## Fyers setup (zaroori)
1. myapi.fyers.in par app banayein.
2. Redirect URI mein wahi URL daalein jo `FYERS_REDIRECT_URI` mein hai (Streamlit app ka URL, end mein `/`). Ye bilkul same hona chahiye.
3. Fyers ka token roz expire hota hai. Har subah Login tab mein "Fyers login link banao" se login karein. Redirect ke baad app apne-aap connect ho jaata hai.
4. Nifty options ka premium aur Crude dono Fyers se aate hain, to Fyers login zaroori hai.

## Secrets
- `NIFTY_STRIKE`: `ATM` (default), `ITM` ya `OTM`
- `NIFTY_EXPIRY`: optional, jaise `2026-12-29`. Holiday par expiry shift ho to yahan date daalein. Khali chhodne par current weekly (Tuesday) use hoti hai.
- `NIFTY_SYMBOL`: optional, default `NIFTY 50`
- `CRUDE_SYMBOL`: optional. Galat ho to exact symbol daalein (jaise `MCX:CRUDEOILM26DECFUT`).

## Notes
- Fyers option symbol format (`NSE:NIFTY26D2924000CE`) standard weekly format par based hai. Live chalane se pehle Fyers ki symbol master se verify karein.
- Setup abhi backtest nahi hua hai. Pehle paper trade karke dekhein.
- Nifty ke liye Twelve Data plan mein `NIFTY 50` symbol supported hona chahiye.
- Streamlit Cloud par `data/state.json` restart hone par reset ho sakti hai.
