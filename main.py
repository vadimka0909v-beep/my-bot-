import os
import asyncio
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.types import (
    InlineKeyboardMarkup, 
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove
)
from aiohttp import web

# =========================================================
# НАСТРОЙКИ
# =========================================================
TOKEN = "8957978373:AAFLVegJcAi8Cuq3SqMmXk9Q4SOSJ8TgzsY"              # Токен от @BotFather
MY_PHONE_NUMBER = "+380632873008"    # Ваш номер телефона
MY_CHAT_ID = 8980459481          # Ваш личный Telegram ID

bot = Bot(token=TOKEN)
dp = Dispatcher()

# =========================================================
# КЛАВИАТУРЫ (Inline для Business-чатов)
# =========================================================

# Шаг 1: Inline-кнопки прямо под приветствием
start_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="🟢 Да", callback_data="yes_start"),
            InlineKeyboardButton(text="🟢 Дааа 😏", callback_data="yes_start")
        ]
    ]
)

# Шаг 2: Авторизация
continue_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Продолжить", callback_data="continue_flow"),
            InlineKeyboardButton(text="❌ Завершить чат", callback_data="end_chat")
        ]
    ]
)

# Шаг 3: Главное меню тем (Inline)
topics_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🤖 Создание бота под заказ", callback_data="topic_bot")],
        [InlineKeyboardButton(text="📊 Сервер FX Funded", callback_data="topic_fx")],
        [InlineKeyboardButton(text="💬 Переписка напрямую со мной", callback_data="topic_direct")],
        [InlineKeyboardButton(text="📞 Связь с менеджером", callback_data="topic_manager")],
        [InlineKeyboardButton(text="❌ Завершить", callback_data="end_chat")]
    ]
)

# Назад в меню
back_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="continue_flow")]
    ]
)

# =========================================================
# ЛОГИКА ОБРАБОТКИ
# =========================================================

async def send_welcome(event: types.Message):
    await event.answer(
        "Здравствуйте! 👋 Вы хотите со мной поговорить?",
        reply_markup=start_inline_keyboard
    )

async def process_yes(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "🔄 Авторизация сессии...\n"
        "🟢 Идентификация успешно завершена!\n\n"
        "Доступ к системе открыт. Выберите действие для продолжения:",
        reply_markup=continue_inline_keyboard
    )
    await callback.answer()

async def process_continue(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "Отлично! 😎 Что именно вас интересует?",
        reply_markup=topics_inline_keyboard
    )
    await callback.answer()

async def process_bot(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "Супер! 🎯 Напишите ниже максимально детально ваш вопрос по разработке бота, "
        "и я обязательно отвечу вам в ближайшее время!",
        reply_markup=back_inline_keyboard
    )
    await callback.answer()

async def process_fx(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "Отлично! 🎯 Напишите ваш вопрос по поводу сервера FX Funded, "
        "и я отвечу вам в ближайшее время!",
        reply_markup=back_inline_keyboard
    )
    await callback.answer()

async def process_direct_chat(callback: types.CallbackQuery):
    user_info = f"@{callback.from_user.username}" if callback.from_user.username else f"ID {callback.from_user.id}"
    
    try:
        await bot.send_message(
            MY_CHAT_ID, 
            f"🚨 **ВЫЗОВ В ЧАТ!**\nПользователь {user_info} хочет пообщаться напрямую!"
        )
    except Exception:
        pass

    await callback.message.edit_text(
        "Отлично! Я передал сигнал. Подключаюсь к диалогу и отвечу вам прямо сюда в ближайшие минуты! ✍️",
        reply_markup=back_inline_keyboard
    )
    await callback.answer()

async def process_manager(callback: types.CallbackQuery):
    await callback.message.edit_text(
        f"Номер менеджера: {MY_PHONE_NUMBER}\nЖдём звонка! 📞",
        reply_markup=back_inline_keyboard
    )
    await callback.answer()

async def process_end_chat(callback: types.CallbackQuery):
    await callback.message.edit_text("Чат завершен. Если потребуется помощь — просто напишите! 👋")
    await callback.answer()

# =========================================================
# РЕГИСТРАЦИЯ ХЭНДЛЕРОВ
# =========================================================

# Сообщения (И обычные, и Telegram Business)
dp.message.register(send_welcome)
dp.business_message.register(send_welcome)

# Колбэки кнопок
dp.callback_query.register(process_yes, F.data == "yes_start")
dp.callback_query.register(process_continue, F.data == "continue_flow")
dp.callback_query.register(process_bot, F.data == "topic_bot")
dp.callback_query.register(process_fx, F.data == "topic_fx")
dp.callback_query.register(process_direct_chat, F.data == "topic_direct")
dp.callback_query.register(process_manager, F.data == "topic_manager")
dp.callback_query.register(process_end_chat, F.data == "end_chat")

# =========================================================
# ВЕБ-СЕРВЕР ДЛЯ RENDER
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
