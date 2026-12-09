

import os
import asyncio
import logging
import time
import requests

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
BINANCE_URL = "https://api.binance.com"

SCAN_INTERVAL = 600
SHORTLIST_SIZE = 40
MIN_SCORE = 15

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


def api_get(endpoint, params=None):
    response = requests.get(
        BINANCE_URL + endpoint,
        params=params,
        timeout=20
    )
    response.raise_for_status()
    return response.json()


def get_universe():
    exchange = api_get("/api/v3/exchangeInfo")
    tickers = api_get("/api/v3/ticker/24hr")

    volumes = {
        item["symbol"]: float(item["quoteVolume"])
        for item in tickers
    }

    pairs = []

    for item in exchange["symbols"]:
        if (
            item["status"] == "TRADING"
            and item["quoteAsset"] == "USDT"
            and item.get("isSpotTradingAllowed", False)
        ):
            symbol = item["symbol"]
            pairs.append({
                "symbol": symbol,
                "volume": volumes.get(symbol, 0)
            })

    return pairs


def get_klines(symbol, interval):
    return api_get(
        "/api/v3/klines",
        {
            "symbol": symbol,
            "interval": interval,
            "limit": 100
        }
    )


def ema(values, period):
    multiplier = 2 / (period + 1)
    result = values[0]

    for value in values[1:]:
        result = (
            value * multiplier
            + result * (1 - multiplier)
        )

    return result


def calculate_rsi(values, period=14):
    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [
        max(change, 0) for change in changes
    ]
    losses = [
        abs(min(change, 0)) for change in changes
    ]

    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def analyze(klines):
    closes = [float(k[4]) for k in klines]
    volumes = [float(k[5]) for k in klines]

    price = closes[-1]

    ema20 = ema(closes[-60:], 20)
    ema50 = ema(closes[-80:], 50)

    rsi = calculate_rsi(closes)

    fast = ema(closes, 12)
    slow = ema(closes, 26)
    macd = fast - slow

    previous_vol = sum(volumes[-21:-1]) / 20
    volume_ratio = (
        volumes[-1] / previous_vol
        if previous_vol else 0
    )

    middle = sum(closes[-20:]) / 20
    variance = sum(
        (x - middle) ** 2 for x in closes[-20:]
    ) / 20

    deviation = variance ** 0.5
    upper = middle + 2 * deviation
    lower = middle - 2 * deviation

    bull = 0
    bear = 0

    if price > ema20:
        bull += 1
    else:
        bear += 1

    if ema20 > ema50:
        bull += 1
    else:
        bear += 1

    if macd > 0:
        bull += 1
    else:
        bear += 1

    if 50 < rsi < 68:
        bull += 1
    elif 32 < rsi < 50:
        bear += 1

    if volume_ratio >= 1.3:
        if closes[-1] > closes[-2]:
            bull += 1
        elif closes[-1] < closes[-2]:
            bear += 1

    if price > middle and price < upper:
        bull += 1
    elif price < middle and price > lower:
        bear += 1

    return {
        "price": price,
        "rsi": rsi,
        "volume": volume_ratio,
        "bull": bull,
        "bear": bear
    }


async def fetch_analysis(symbol, interval):
    try:
        klines = await asyncio.to_thread(
            get_klines, symbol, interval
        )

        return analyze(klines)

    except Exception as error:
        logging.warning(
            "%s %s: %s",
            symbol, interval, error
        )
        return None


async def scan_market():
    pairs = await asyncio.to_thread(get_universe)

    logging.info("USDT pariteleri: %s", len(pairs))

    semaphore = asyncio.Semaphore(8)

    async def first_scan(pair):
        async with semaphore:
            result = await fetch_analysis(
                pair["symbol"], "15m"
            )
            return pair, result

    first_results = await asyncio.gather(
        *(first_scan(pair) for pair in pairs)
    )

    candidates = [
        (pair, result)
        for pair, result in first_results
        if result is not None
    ]

    candidates.sort(
        key=lambda item: item[0]["volume"],
        reverse=True
    )

    candidates = candidates[:SHORTLIST_SIZE]

    async def confirm(pair, base):
        async with semaphore:
            five, hourly = await asyncio.gather(
                fetch_analysis(pair["symbol"], "5m"),
                fetch_analysis(pair["symbol"], "1h")
            )

        if not five or not hourly:
            return None

        bull = (
            base["bull"] * 2
            + five["bull"]
            + hourly["bull"]
        )

        bear = (
            base["bear"] * 2
            + five["bear"]
            + hourly["bear"]
        )

        difference = abs(bull - bear)

        if max(bull, bear) < MIN_SCORE:
            return None

        if difference < 5:
            return None

        direction = (
            "YÜKSELİŞ 🟢"
            if bull > bear
            else "DÜŞÜŞ 🔴"
        )

        return {
            "symbol": pair["symbol"],
            "direction": direction,
            "score": max(bull, bear),
            "price": base["price"],
            "rsi": base["rsi"],
            "volume": base["volume"]
        }

    results = await asyncio.gather(
        *(
            confirm(pair, base)
            for pair, base in candidates
        )
    )

    signals = [
        item for item in results
        if item is not None
    ]

    signals.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return signals


def format_signals(signals):
    if not signals:
        return "Güçlü ve doğrulanmış sinyal bulunamadı."

    message = "🛰 WISERADAR AI\n"
    message += "━━━━━━━━━━━━━━\n"

    for item in signals[:10]:
        message += (
            f"\n{item['symbol']}\n"
            f"Yön: {item['direction']}\n"
            f"Puan: {item['score']}/24\n"
            f"Fiyat: {item['price']:.8g}\n"
            f"RSI: {item['rsi']:.1f}\n"
            f"Hacim: {item['volume']:.2f}x\n"
            "━━━━━━━━━━━━━━\n"
        )

    message += (
        "\nNot: Bunlar teknik sinyallerdir, "
        "garantili fiyat tahmini değildir."
    )

    return message


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    subscribers = context.application.bot_data.setdefault(
        "subscribers", set()
    )

    subscribers.add(update.effective_chat.id)

    await update.message.reply_text(
        "🛰 WiseRadar AI aktif!\n"
        "Otomatik tarama: 10 dakika\n\n"
        "/scan - Piyasayı tara\n"
        "/status - Sistem durumu"
    )


async def scan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🔎 Binance piyasası taranıyor. "
        "Bu işlem biraz sürebilir."
    )

    try:
        signals = await scan_market()

        await update.message.reply_text(
            format_signals(signals)
        )

    except Exception:
        logging.exception("Tarama hatası")
        await update.message.reply_text(
            "⚠️ Tarama başarısız. "
            "Binance bağlantısını kontrol edin."
        )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🟢 WiseRadar AI çalışıyor.\n"
        "📡 Binance Spot bağlantısı hazır.\n"
        "⏱ Tarama aralığı: 10 dakika.\n"
        "📊 Çoklu zaman dilimi analizi aktif."
    )


async def automatic_scanner(app):
    while True:
        await asyncio.sleep(SCAN_INTERVAL)

        subscribers = app.bot_data.get(
            "subscribers", set()
        )

        if not subscribers:
            continue

        try:
            signals = await scan_market()
            message = format_signals(signals)

            for chat_id in list(subscribers):
                await app.bot.send_message(
                    chat_id=chat_id,
                    text=message
                )

        except Exception:
            logging.exception("Otomatik tarama hatası")


async def post_init(app):
    app.create_task(automatic_scanner(app))


def main():
    if not TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN tanımlanmamış!"
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("scan", scan))
    app.add_handler(CommandHandler("status", status))

    logging.info("WiseRadar AI başlatılıyor...")
    app.run_polling()


if __name__ == "__main__":
    main()
