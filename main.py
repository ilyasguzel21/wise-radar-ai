
import os
import logging
import requests
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
BINANCE_URL = "https://api.binance.com"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

def get_binance_pairs():
    response = requests.get(
        f"{BINANCE_URL}/api/v3/exchangeInfo",
        timeout=20
    )
    response.raise_for_status()

    data = response.json()

    return [
        item["symbol"]
        for item in data["symbols"]
        if item["status"] == "TRADING"
        and item["quoteAsset"] == "USDT"
        and item["isSpotTradingAllowed"]
    ]

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🛰 WiseRadar AI aktif!\n\n"
        "Binance Spot bağlantısı hazır.\n\n"
        "/scan - USDT paritelerini tara\n"
        "/status - Sistem durumunu göster"
    )

async def scan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🔎 Binance Spot pariteleri taranıyor..."
    )

    try:
        pairs = get_binance_pairs()

        await update.message.reply_text(
            f"✅ Binance bağlantısı başarılı!\n"
            f"📊 İşlem gören USDT Spot paritesi: {len(pairs)}\n\n"
            f"İlk 20 parite:\n"
            + "\n".join(pairs[:20])
        )

    except Exception as error:
        logging.exception("Binance tarama hatası")
        await update.message.reply_text(
            f"⚠️ Tarama hatası: {str(error)[:300]}"
        )

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🟢 WiseRadar AI çalışıyor.\n"
        "🔌 Telegram bağlantısı aktif.\n"
        "📡 Binance Spot bağlantısı hazır."
    )

def main():
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN tanımlanmamış!")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("scan", scan))
    app.add_handler(CommandHandler("status", status))

    logging.info("WiseRadar AI başlatılıyor...")
    app.run_polling()

if __name__ == "__main__":
    main()
