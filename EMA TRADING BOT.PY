import time
import pandas as pd
from alpaca_trade_api import REST, TimeFrame, TimeFrameUnit

# 
# API_KEY    = 
# API_SECRET = 
# BASE_URL   =

#
# TICKERS = ["AAPL", "MSFT", "GOOGL", "AMZN", "TSLA", "NVDA", "NFLX", "PLTR", "NOC", "ASML", "AMD", "META" ,"SNDK" ,"LLY"]

#
CHART_TIMEFRAME = "15min"

# 
EMA_FAST_WINDOW = 9
EMA_SLOW_WINDOW = 21

#
USE_DYNAMIC_QTY   = False
QTY_PER_TRADE     = 20
CAPITAL_PER_TRADE = 10000

#
USE_TRAILING_STOP  = True
TRAIL_TYPE         = "price"    
TRAIL_PERCENT      = 1.0        
TRAIL_PRICE        = 10        
#
FILL_WAIT_SECONDS  = 5          
FILL_POLL_INTERVAL = 1          
TRAIL_STOP_RETRIES = 5          
TRAIL_STOP_RETRY_DELAY = 2      

#
LOOP_INTERVAL = 60


# 
def resolve_timeframe(tf_string):
    mapping = {
        "1min"  : TimeFrame(1,  TimeFrameUnit.Minute),
        "5min"  : TimeFrame(5,  TimeFrameUnit.Minute),
        "15min" : TimeFrame(15, TimeFrameUnit.Minute),
        "30min" : TimeFrame(30, TimeFrameUnit.Minute),
        "1hour" : TimeFrame(1,  TimeFrameUnit.Hour),
        "1day"  : TimeFrame(1,  TimeFrameUnit.Day),
    }
    if tf_string not in mapping:
        print(f" Unknown timeframe '{tf_string}'. Defaulting to '5min'.")
        return mapping["5min"]
    return mapping[tf_string]

ALPACA_TIMEFRAME = resolve_timeframe(CHART_TIMEFRAME)

#
api = REST(API_KEY, API_SECRET, BASE_URL)

# 
def is_market_open():
    try:
        clock = api.get_clock()
        return clock.is_open
    except Exception as e:
        print(f"  Could not check market hours: {e}")
        #return False


# 
def get_positions():
    
    try:
        positions = api.list_positions()
        return {p.symbol: float(p.qty) for p in positions}
    except Exception as e:
        print(f"  Could not fetch positions: {e}")
        return {}


# 
def wait_for_fill(order_id, symbol, timeout=FILL_WAIT_SECONDS):
   
    print(f"   Waiting for order {order_id} to fill...")
    elapsed = 0
    while elapsed < timeout:
        try:
            order = api.get_order(order_id)
            if order.status == "filled":
                print(f"   Order filled for {symbol} @ {order.filled_avg_price}")
                return True
            elif order.status in ("canceled", "expired", "rejected"):
                print(f"   Order {order_id} ended with status: {order.status}")
                return False
        except Exception as e:
            print(f"   Error checking order status: {e}")
        time.sleep(FILL_POLL_INTERVAL)
        #elapsed += FILL_POLL_INTERVAL

    print(f"   Order fill timeout for {symbol} after {timeout}s — proceeding anyway")
    return False


# 
def get_open_trailing_stops(symbol):
    
    try:
        orders = api.list_orders(status="open", symbols=[symbol])
        return [o for o in orders if o.type == "trailing_stop"]
    except Exception as e:
        print(f"   Could not fetch open orders for {symbol}: {e}")
        return []


# 
def place_trailing_stop(symbol, qty, side):
    
    if not USE_TRAILING_STOP:
        return

    # 
    existing = get_open_trailing_stops(symbol)
    if existing:
        print(f"   Trailing stop already active for {symbol} — skipping duplicate")
        return

    order_params = dict(
        symbol=symbol,
        qty=qty,
        side=side,
        type="trailing_stop",
        time_in_force="gtc",
    )

    if TRAIL_TYPE == "percent":
        order_params["trail_percent"] = TRAIL_PERCENT
        label = f"{TRAIL_PERCENT}%"
    else:
        order_params["trail_price"] = TRAIL_PRICE
        label = f"${TRAIL_PRICE}"

    # 
    for attempt in range(1, TRAIL_STOP_RETRIES + 1):
        try:
            api.submit_order(**order_params)
            print(f"    Trailing Stop set for {symbol} | Trail: {label} | Side: {side.upper()} | Attempt: {attempt}")
            return 

        except Exception as e:
            print(f"    Trailing stop attempt {attempt}/{TRAIL_STOP_RETRIES} failed for {symbol}: {e}")
            if attempt < TRAIL_STOP_RETRIES:
                print(f"  Retrying in {TRAIL_STOP_RETRY_DELAY}s...")
                time.sleep(TRAIL_STOP_RETRY_DELAY)
            else:
                
                print(f"   CRITICAL: Trailing stop FAILED for {symbol} after {TRAIL_STOP_RETRIES} attempts!")
                print(f"   Position is UNPROTECTED — monitor manually or close position!")


# 
def cancel_trailing_stops(symbol):
    existing = get_open_trailing_stops(symbol)
    for order in existing:
        try:
            api.cancel_order(order.id)
            print(f"   Cancelled trailing stop for {symbol} (ID: {order.id})")
        except Exception as e:
            print(f"   Could not cancel trailing stop {order.id}: {e}")


# 
def recover_unprotected_positions():
    
    print("\n  Checking for unprotected positions...")
    positions = get_positions()

    if not positions:
        print("   No open positions found.")
        return

    for symbol, qty in positions.items():
        existing_stops = get_open_trailing_stops(symbol)
        if existing_stops:
            print(f"  {symbol} — trailing stop already active (qty: {qty})")
        else:
            print(f"   {symbol} has NO trailing stop! Placing one now...")
            if qty > 0:
                
                place_trailing_stop(symbol, int(qty), side="sell")
            elif qty < 0:
                
                place_trailing_stop(symbol, abs(int(qty)), side="buy")


# 
def get_qty(symbol):
    if not USE_DYNAMIC_QTY:
        return QTY_PER_TRADE
    try:
        last_price = float(api.get_latest_trade(symbol).price)
        qty = int(CAPITAL_PER_TRADE // last_price)
        return max(qty, 1)
    except Exception as e:
        print(f"   Could not get price for {symbol}, defaulting qty=1: {e}")
        return 1


# 
def exponential_moving_average_strat(df):
    df = df.copy()
    df.columns = df.columns.str.lower()

    if 'close' not in df.columns:
        print(f"   'close' not found. Columns: {df.columns.tolist()}")
        return "hold"

    df["ema_fast"] = df['close'].ewm(span=EMA_FAST_WINDOW, adjust=False).mean()
    df["ema_slow"] = df['close'].ewm(span=EMA_SLOW_WINDOW, adjust=False).mean()

    fast  = df["ema_fast"].iloc[-1]
    slow  = df["ema_slow"].iloc[-1]
    close = df["close"].iloc[-1]

    if pd.isna(fast) or pd.isna(slow):
        print(f"   Not enough data for EMA yet (need {EMA_SLOW_WINDOW} bars)")
        return "hold"

    print(f"   Close: {close:.4f} | EMA Fast ({EMA_FAST_WINDOW}): {fast:.4f} | EMA Slow ({EMA_SLOW_WINDOW}): {slow:.4f}")

    if fast > slow:
        return "buy"
    elif fast < slow:
        return "sell"
    else:
        return "hold"


# 
def place_order(signal, symbol, qty):
   
    try:
        positions   = get_positions()
        current_qty = positions.get(symbol, 0)

        # 
        if signal == "buy":

            if current_qty < 0:
                
                cancel_trailing_stops(symbol)
                close_order = api.submit_order(
                    symbol=symbol,
                    qty=abs(int(current_qty)),
                    side="buy",
                    type="market",
                    time_in_force="day"
                )
                print(f"   Closing SHORT for {symbol} (qty: {abs(int(current_qty))})")
                wait_for_fill(close_order.id, symbol)

                open_order = api.submit_order(
                    symbol=symbol,
                    qty=qty,
                    side="buy",
                    type="market",
                    time_in_force="day"
                )
                print(f"   Opening LONG for {symbol} (qty: {qty})")
                filled = wait_for_fill(open_order.id, symbol)   
                if filled:
                    place_trailing_stop(symbol, qty, side="sell")
                else:
                    
                    place_trailing_stop(symbol, qty, side="sell")

            elif current_qty == 0:
                
                open_order = api.submit_order(
                    symbol=symbol,
                    qty=qty,
                    side="buy",
                    type="market",
                    time_in_force="day"
                )
                print(f"  Opening LONG for {symbol} (qty: {qty})")
                filled = wait_for_fill(open_order.id, symbol)   
                if filled:
                    place_trailing_stop(symbol, qty, side="sell")
                else:
                    place_trailing_stop(symbol, qty, side="sell")

            else:
                print(f"    Already LONG on {symbol} ({int(current_qty)} shares) — skipping")
                
                existing_stops = get_open_trailing_stops(symbol)
                if not existing_stops:
                    print(f"    Missing trailing stop on existing LONG! Placing now...")
                    place_trailing_stop(symbol, int(current_qty), side="sell")

        
        elif signal == "sell":

            if current_qty > 0:
                
                cancel_trailing_stops(symbol)
                close_order = api.submit_order(
                    symbol=symbol,
                    qty=int(current_qty),
                    side="sell",
                    type="market",
                    time_in_force="day"
                )
                print(f"  Closing LONG for {symbol} (qty: {int(current_qty)})")
                wait_for_fill(close_order.id, symbol)

        
                open_order = api.submit_order(
                    symbol=symbol,
                    qty=qty,
                    side="sell",
                    type="market",
                    time_in_force="day"
                )
                print(f"   Opening SHORT for {symbol} (qty: {qty})")
                filled = wait_for_fill(open_order.id, symbol)   
                if filled:
                    place_trailing_stop(symbol, qty, side="buy")
                else:
                    place_trailing_stop(symbol, qty, side="buy")

            elif current_qty == 0:
                
#                open_order = api.submit_order(
                    symbol=symbol,
                    qty=qty,
                    side="sell",
                    type="market",
                    time_in_force="day"
                )
                print(f"  Opening SHORT for {symbol} (qty: {qty})")
                filled = wait_for_fill(open_order.id, symbol)   
                if filled:
                    place_trailing_stop(symbol, qty, side="buy")
                else:
                    place_trailing_stop(symbol, qty, side="buy")

            else:
                print(f"    Already SHORT on {symbol} ({int(current_qty)} shares) — skipping")
                
                existing_stops = get_open_trailing_stops(symbol)
                if not existing_stops:
                    print(f"   Missing trailing stop on existing SHORT! Placing now...")
                    place_trailing_stop(symbol, abs(int(current_qty)), side="buy")

    except Exception as e:
        print(f"  Order error for {symbol}: {e}")


print("=" * 55)
print("           EMA TRADING BOT            ")
print("=" * 55)
print(f"  Tickers       : {', '.join(TICKERS)}")
print(f"  Timeframe     : {CHART_TIMEFRAME}")
print(f"  EMA           : Fast={EMA_FAST_WINDOW} | Slow={EMA_SLOW_WINDOW}")
if USE_DYNAMIC_QTY:
    print(f"  Quantity      : Dynamic (${CAPITAL_PER_TRADE}/trade)")
else:
    print(f"  Quantity      : Fixed ({QTY_PER_TRADE} shares/trade)")
if USE_TRAILING_STOP:
    trail_label = f"{TRAIL_PERCENT}%" if TRAIL_TYPE == "percent" else f"${TRAIL_PRICE}"
    print(f"  Trailing Stop : {trail_label} ({TRAIL_TYPE}) | Retries: {TRAIL_STOP_RETRIES}")
else:
    print(f"  Trailing Stop : Disabled")
print(f"  Fill Wait     : {5}s (before placing trailing stop)")
print(f"  Scan Interval : Every {LOOP_INTERVAL}s")
print("=" * 55)
#
recover_unprotected_positions()
# 
while True:
    print(f"\n  {time.strftime('%Y-%m-%d %H:%M:%S')} — Scanning markets...")

    if not is_market_open():
        print(" Market is closed. Retrying in 1 minute...")
        time.sleep(LOOP_INTERVAL)
        continue

    for ticker in TICKERS:
        print(f"\n   {ticker}")
        try:
            
            bars = api.get_bars(ticker, ALPACA_TIMEFRAME, limit=100).df

            
            if isinstance(bars.columns, pd.MultiIndex):
                bars = bars.xs(ticker, axis=1, level=1)

            
            signal = exponential_moving_average_strat(bars)
            print(f"  Signal : {signal.upper()}")

            if signal != "hold":
                qty = get_qty(ticker)
                place_order(signal, ticker, qty)
            else:
                print(f"  No action (HOLD)")

        except Exception as e:
            print(f"   Error processing {ticker}: {e}")

    print(f"\n  Waiting {LOOP_INTERVAL}s for next scan...")
    time.sleep(LOOP_INTERVAL)