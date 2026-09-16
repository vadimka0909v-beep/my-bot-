import ccxt.async_support as ccxt
import pandas as pd

bybit = ccxt.bybit({
    'enableRateLimit': True,
    'options': {'defaultType': 'future'}
})

def calculate_rsi(prices, period=14):
    """Чистый и быстрый расчёт RSI без сторонних библиотек"""
    if len(prices) < period + 1:
        return 50.0
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    val = rsi.iloc[-1]
    return float(val) if pd.notna(val) else 50.0

async def get_all_usdt_tickers():
    try:
        markets = await bybit.load_markets()
        pairs = [
            symbol.split('/')[0] for symbol, market in markets.items() 
            if market.get('swap') and market.get('settle') == 'USDT' and market.get('active')
        ]
        return sorted(list(set(pairs)))
    except Exception as e:
        print(f"Ошибка загрузки тикеров: {e}")
        return ["BTC", "ETH", "SOL", "SUI"]

async def get_coin_full_analysis(symbol: str):
    try:
        clean_symbol = symbol.upper().replace("USDT", "")
        full_symbol = f"{clean_symbol}/USDT:USDT"

        ticker = await bybit.fetch_ticker(full_symbol)
        
        funding_info = await bybit.fetch_funding_rate(full_symbol)
        funding_rate = funding_info.get('fundingRate', 0) * 100 if funding_info else 0.0

        oi_info = await bybit.fetch_open_interest(full_symbol)
        open_interest = oi_info.get('openInterestAmount', 0) if oi_info else 0.0

        orderbook = await bybit.fetch_order_book(full_symbol, limit=50)
        bids_vol = sum([bid[1] for bid in orderbook['bids']])
        asks_vol = sum([ask[1] for ask in orderbook['asks']])
        total_vol = bids_vol + asks_vol
        buy_imbalance = (bids_vol / total_vol * 100) if total_vol > 0 else 50.0

        ohlcv_1h = await bybit.fetch_ohlcv(full_symbol, timeframe='1h', limit=50)
        df = pd.DataFrame(ohlcv_1h, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        rsi_1h = calculate_rsi(df['close'], period=14)

        return {
            'symbol': clean_symbol,
            'price': ticker.get('last', 0.0),
            'change_24h': round(ticker.get('percentage', 0.0), 2),
            'volume_24h': round(ticker.get('quoteVolume', 0.0), 2),
            'funding_rate': round(funding_rate, 4),
            'open_interest': round(open_interest, 2),
            'buy_imbalance': round(buy_imbalance, 1),
            'sell_imbalance': round(100 - buy_imbalance, 1),
            'rsi_1h': round(rsi_1h, 1)
        }
    except Exception as e:
        print(f"Ошибка получения данных по {symbol}: {e}")
        return None
