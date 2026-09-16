import os
import asyncio
from aiohttp import web
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, ReplyKeyboardRemove
from bybit_service import get_all_usdt_tickers, get_coin_full_analysis

# --- КОНФИГУРАЦИЯ ---
BOT_TOKEN = os.getenv("BOT_TOKEN", "8957978373:AAHw4P6_m3U69N-_J4iH07ZJ0S0m7Z3p3v0")
MY_CHAT_ID = int(os.getenv("MY_CHAT_ID", "8957978373"))
PORT = int(os.getenv("PORT", 8080))
WEBAPP_URL = os.getenv("RENDER_EXTERNAL_URL", "https://holost-v.onrender.com")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# --- КНОПКИ ГЛАВНОГО МЕНЮ ---
def get_main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📈 Трейдинг Сканер (Mini App)", web_app=WebAppInfo(url=WEBAPP_URL))],
        [InlineKeyboardButton(text="🎁 Бот під замовлення [🔥 Популярне]", callback_dict="order_bot")],
        [InlineKeyboardButton(text="📊 Сервер FX Funded [🟢 Онлайн]", callback_dict="fx_server")],
        [InlineKeyboardButton(text="💬 Прямий зв'язок [⚡ Швидка відповідь]", callback_dict="direct_contact")],
        [InlineKeyboardButton(text="📞 Зв'язок з менеджером [⏳ Очікування]", callback_dict="manager_contact")]
    ])

# --- ОБРАБОТЧИКИ КОМАНД И КНОПОК ---
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    await message.answer(
        "Вітаю! 👋\nЯ готовий допомогти з аналітикою та послугами.\nОберіть потрібний розділ нижче:",
        reply_markup=get_main_keyboard()
    )

@dp.callback_query(F.data == "order_bot")
async def process_order_bot(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "🤖 **Розробка ботів під замовлення**\n\nСтворимо робота будь-якої складності для вашого бізнесу чи трейдингу.",
        reply_markup=get_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "fx_server")
async def process_fx_server(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "📊 **Сервер FX Funded**\n\nСервер працює в штатному режимі. Усі системи стабільні [🟢 Онлайн].",
        reply_markup=get_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "direct_contact")
async def process_direct_contact(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "💬 **Прямий зв'язок**\n\nНапишіть ваше запитання сюди, і ми відповімо найближчим часом!",
        reply_markup=get_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "manager_contact")
async def process_manager_contact(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "📞 **Зв'язок з менеджером**\n\nЗапит відправлено. Менеджер зв'яжеться з вами найближчим часом.",
        reply_markup=get_main_keyboard()
    )
    await callback.answer()

# --- ВЕБ-СЕРВЕР ДЛЯ MINI APP ---
async def handle_index(request):
    with open("index.html", "r", encoding="utf-8") as f:
        html = f.read()
    return web.Response(text=html, content_type="text/html")

async def handle_tickers(request):
    tickers = await get_all_usdt_tickers()
    return web.json_response(tickers)

async def handle_analysis(request):
    symbol = request.query.get("symbol", "BTC")
    data = await get_coin_full_analysis(symbol)
    return web.json_response(data if data else {})

async def handle_health(request):
    return web.Response(text="Bot is LIVE")

async def main():
    # Настройка маршрутов веб-сервера
    app = web.Application()
    app.router.add_get('/', handle_index)
    app.router.add_get('/health', handle_health)
    app.router.add_get('/api/tickers', handle_tickers)
    app.router.add_get('/api/analysis', handle_analysis)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', PORT)
    await site.start()
    print(f"Веб-сервер запущен на порту {PORT}")

    # Запуск поллинга бота
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())
