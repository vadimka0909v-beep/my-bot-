import os
import asyncio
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
# НАСТРОЙКИ (Укажите ваши данные)
# =========================================================
TOKEN = "8957978373:AAH6SK5kb35KObnNhR6HBzso_JKTPrebbHY"              # Токен от @BotFather
MY_PHONE_NUMBER = "+380632873008"    # Ваш номер телефона
MY_CHAT_ID = 8980459481            # Ваш личный Telegram ID (из @userinfobot)

bot = Bot(token=TOKEN)
dp = Dispatcher()

# =========================================================
# КЛАВИАТУРЫ
# =========================================================

# Шаг 1: Начальный приветственный выбор
start_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🟢 Да"), KeyboardButton(text="🟢 Дааа 😏")]
    ],
    resize_keyboard=True,
    one_time_keyboard=True
)

# Шаг 1 (Возврат): Выбор при возврате в начало
continue_dialog_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🟢 Да, продолжить"), KeyboardButton(text="❌ Завершить")]
    ],
    resize_keyboard=True,
    one_time_keyboard=True
)

# Шаг 2: Проверка (Инлайн-кнопки)
continue_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Продолжить", callback_data="continue_flow"),
            InlineKeyboardButton(text="❌ Завершить чат", callback_data="end_chat")
        ]
    ]
)

# Шаг 3: Главное меню тем (с кнопкой "Назад")
topics_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🤖 Создание бота под заказ")],
        [KeyboardButton(text="📊 Сервер FX Funded")],
        [KeyboardButton(text="💬 Переписка напрямую со мной")],
        [KeyboardButton(text="📞 Связь с менеджером")],
        [KeyboardButton(text="⬅️ Назад")]
    ],
    resize_keyboard=True
)

# Шаг 4: Возврат из конкретной темы назад в Главное меню
back_to_menu_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="⬅️ Назад в меню")]
    ],
    resize_keyboard=True
)

# =========================================================
# ЛОГИКА ОБРАБОТКИ СООБЩЕНИЙ
# =========================================================

# Старт команды /start
@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    await message.answer(
        "Здравствуйте! 👋 Вы хотите со мной поговорить?",
        reply_markup=start_keyboard
    )

# Назад к самому началу (из Главного меню)
@dp.message(F.text == "⬅️ Назад")
async def back_to_start(message: types.Message):
    await message.answer(
        "Желаете продолжить диалог?",
        reply_markup=continue_dialog_keyboard
    )

# Завершение чата (кнопкой или текстом)
@dp.message(F.text == "❌ Завершить")
@dp.callback_query(F.data == "end_chat")
async def process_end_chat(event: types.Message | types.CallbackQuery):
    msg_text = "Чат завершен. Если потребуется помощь — просто напишите /start! 👋"
    if isinstance(event, types.CallbackQuery):
        await event.message.delete()
        await event.message.answer(msg_text)
        await event.answer()
    else:
        await event.answer(msg_text, reply_markup=ReplyKeyboardRemove())

# Подтверждение согласия (Шаг 1 -> Шаг 2)
@dp.message(F.text.in_(["🟢 Да", "🟢 Дааа 😏", "🟢 Да, продолжить"]))
async def process_yes(message: types.Message):
    await message.answer(
        "🔄 Авторизация сессии...\n"
        "🟢 Идентификация успешно завершена!\n\n"
        "Доступ к системе открыт. Выберите действие для продолжения:",
        reply_markup=continue_inline_keyboard
    )

# Главное меню выбора тем (Шаг 2 -> Шаг 3 или Возврат из шага 4)
@dp.callback_query(F.data == "continue_flow")
@dp.message(F.text == "⬅️ Назад в меню")
async def process_continue(event: types.Message | types.CallbackQuery):
    text_content = "Отлично! 😎 Что именно вас интересует?"
    
    if isinstance(event, types.CallbackQuery):
        await event.message.delete()
        await event.message.answer(text_content, reply_markup=topics_keyboard)
        await event.answer()
    else:
        await event.answer(text_content, reply_markup=topics_keyboard)

# Тема 1: Бот под заказ
@dp.message(F.text == "🤖 Создание бота под заказ")
async def process_bot(message: types.Message):
    await message.answer(
        "Супер! 🎯 Напишите ниже максимально детально ваш вопрос по разработке бота, "
        "и я обязательно отвечу вам в ближайшее время!",
        reply_markup=back_to_menu_keyboard
    )

# Тема 2: FX Funded
@dp.message(F.text == "📊 Сервер FX Funded")
async def process_fx(message: types.Message):
    await message.answer(
        "Отлично! 🎯 Напишите ваш вопрос по поводу сервера FX Funded, "
        "и я отвечу вам в ближайшее время!",
        reply_markup=back_to_menu_keyboard
    )

# Тема 3: Переписка напрямую со мной
@dp.message(F.text == "💬 Переписка напрямую со мной")
async def process_direct_chat(message: types.Message):
    user_info = f"@{message.from_user.username}" if message.from_user.username else f"ID {message.from_user.id}"
    
    try:
        await bot.send_message(
            MY_CHAT_ID, 
            f"🚨 **ВЫЗОВ В ЧАТ!**\nПользователь {user_info} хочет пообщаться напрямую!"
        )
    except Exception:
        pass

    await message.answer(
        "Отлично! Я передал сигнал. Подключаюсь к диалогу и отвечу вам прямо сюда в ближайшие минуты! ✍️",
        reply_markup=back_to_menu_keyboard
    )

# Тема 4: Менеджер
@dp.message(F.text == "📞 Связь с менеджером")
async def process_manager(message: types.Message):
    await message.answer(
        f"Номер менеджера: {MY_PHONE_NUMBER}\n"
        "Ждём звонка! 📞",
        reply_markup=back_to_menu_keyboard
    )

# Перехват любых других сообщений
@dp.message()
async def default_fallback(message: types.Message):
    await message.answer(
        "Желаете продолжить диалог?",
        reply_markup=continue_dialog_keyboard
    )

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
