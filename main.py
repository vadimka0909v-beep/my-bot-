import asyncio
import os
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.types import (
    ReplyKeyboardMarkup, 
    KeyboardButton, 
    InlineKeyboardMarkup, 
    InlineKeyboardButton,
    ReplyKeyboardRemove
)
from aiohttp import web

# =========================================================
# НАСТРОЙКИ (Укажите ваши данные здесь)
# =========================================================
TOKEN = "8957978373:AAHtwGWuDuFAhaCpS5QvSXACdQVzeTNZVy0"            # Вставьте токен от @BotFather
MY_PHONE_NUMBER = "+380632873008"  # Вставьте ваш номер телефона

bot = Bot(token=TOKEN)
dp = Dispatcher()

# =========================================================
# КЛАВИАТУРЫ (КНОПКИ)
# =========================================================

# 1. Шаг 1: Шуточные варианты «Да» (Reply-клавиатура)
yes_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🟢 Да"), KeyboardButton(text="🟢 Дааа 😏")]
    ],
    resize_keyboard=True,
    one_time_keyboard=True
)

# 2. Шаг 2: Инлайн-кнопки по центру (Продолжить / Завершить)
continue_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Продолжить", callback_data="continue_flow"),
            InlineKeyboardButton(text="❌ Завершить чат", callback_data="end_chat")
        ]
    ]
)

# 3. Шаг 3: Главное меню тем (Reply-клавиатура)
topics_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🤖 Создание бота под заказ")],
        [KeyboardButton(text="📊 Сервер FX Funded / Проп-трейдинг")],
        [KeyboardButton(text="📞 Связь с менеджером")]
    ],
    resize_keyboard=True
)

# =========================================================
# ОБРАБОТЧИКИ СООБЩЕНИЙ И ЛОГИКА
# =========================================================

# Приветствие на любую команду /start или первое сообщение
@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    await message.answer(
        "Здравствуйте! 👋 Вы хотите со мной поговорить?",
        reply_markup=yes_keyboard
    )

# Обработка нажатия «Да» или «Дааа»
@dp.message(F.text.in_(["🟢 Да", "🟢 Дааа 😏"]))
async def process_yes(message: types.Message):
    # Удаляем предыдущую клавиатуру и показываем загрузку
    loading_msg = await message.answer(
        "⚙️ Аккаунт использует открытые доступы... Загрузка данных... ⏳",
        reply_markup=ReplyKeyboardRemove()
    )
    
    # Пауза 1.5 секунды для имитации системной проверки
    await asyncio.sleep(1.5)
    
    # Редактируем сообщение на результат с инлайн-кнопками по центру
    await loading_msg.edit_text(
        "❇️ Проверка завершена успешно! Желаете продолжить?",
        reply_markup=continue_inline_keyboard
    )

# Нажатие на инлайн-кнопку «Завершить чат»
@dp.callback_query(F.data == "end_chat")
async def process_end_chat(callback: types.CallbackQuery):
    await callback.message.delete()
    await callback.message.answer(
        "Чат завершен. Потребуется помощь — просто напишите снова! 👋"
    )
    await callback.answer()

# Нажатие на инлайн-кнопку «Продолжить»
@dp.callback_query(F.data == "continue_flow")
async def process_continue(callback: types.CallbackQuery):
    await callback.message.delete()
    await callback.message.answer(
        "Отлично, я так и думал! 😎 Что именно вас интересует?",
        reply_markup=topics_keyboard
    )
    await callback.answer()

# Обработка выбора тем «Создание бота» и «Сервер FX Funded»
@dp.message(F.text.in_(["🤖 Создание бота под заказ", "📊 Сервер FX Funded / Проп-трейдинг"]))
async def process_topics(message: types.Message):
    await message.answer(
        "Супер! 🎯 Напишите ниже максимально детально ваш вопрос по этой теме, "
        "и я обязательно отвечу вам в ближайшее время!"
    )

# Обработка выбора темы «Связь с менеджером»
@dp.message(F.text == "📞 Связь с менеджером")
async def process_manager(message: types.Message):
    await message.answer(
        f"Номер менеджера: {MY_PHONE_NUMBER}\n"
        "Ждём звонка! 📞"
    )

# Обработчик для любых других входящих текстов (перенаправление на старт)
@dp.message()
async def default_fallback(message: types.Message):
    await message.answer(
        "Здравствуйте! 👋 Вы хотите со мной поговорить?",
        reply_markup=yes_keyboard
    )

# =========================================================
# ВЕБ-СЕРВЕР ДЛЯ ОБХОДА PORT TIMEOUT НА RENDER
# =========================================================
async def handle(request):
    return web.Response(text="Bot is LIVE")

async def main():
    app = web.Application()
    app.router.add_get("/", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
