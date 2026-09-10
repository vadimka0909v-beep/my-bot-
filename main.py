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
# НАСТРОЙКИ
# =========================================================
TOKEN = "8957978373:AAF4SGq2ULJqTLc2htlgOFg4Wwo91lSS_SY"              # Токен от @BotFather
MY_PHONE_NUMBER = "+380632873008"    # Ваш номер телефона
MY_CHAT_ID = 8980459481             # Ваш личный Telegram ID (для уведомлений)

bot = Bot(token=TOKEN)
dp = Dispatcher()

# =========================================================
# КЛАВИАТУРЫ
# =========================================================

# Шаг 1: Приветствие
yes_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🟢 Да"), KeyboardButton(text="🟢 Дааа 😏")]
    ],
    resize_keyboard=True,
    one_time_keyboard=True
)

# Шаг 2: Проверка (Инлайн)
continue_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Продолжить", callback_data="continue_flow"),
            InlineKeyboardButton(text="❌ Завершить чат", callback_data="end_chat")
        ]
    ]
)

# Шаг 3: Главное меню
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

# Шаг 4: Возврат в меню
back_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="⬅️ Назад в меню")]
    ],
    resize_keyboard=True
)

# =========================================================
# ЛОГИКА ОБРАБОТКИ СООБЩЕНИЙ (Личные + Бизнес-чат)
# =========================================================

# Старт или Назад к Шагу 1
@dp.message(CommandStart())
@dp.message(F.text == "⬅️ Назад")
@dp.business_message(CommandStart())
@dp.business_message(F.text == "⬅️ Назад")
async def start_cmd(message: types.Message):
    await message.answer(
        "Здравствуйте! 👋 Вы хотите со мной поговорить?",
        reply_markup=yes_keyboard
    )

# Анимация загрузки при клике "Да" / "Дааа"
@dp.message(F.text.in_(["🟢 Да", "🟢 Дааа 😏"]))
@dp.business_message(F.text.in_(["🟢 Да", "🟢 Дааа 😏"]))
async def process_yes(message: types.Message):
    loading_msg = await message.answer(
        "🔄 Авторизация сессии...",
        reply_markup=ReplyKeyboardRemove()
    )
    await asyncio.sleep(1.0)
    
    await loading_msg.edit_text("⏳ Синхронизация профиля и проверка доступов...")
    await asyncio.sleep(1.0)
    
    await loading_msg.edit_text(
        "🟢 Идентификация успешно завершена\n\n"
        "Доступ к системе открыт. Выберите действие для продолжения:",
        reply_markup=continue_inline_keyboard
    )

# Кнопка Завершить чат
@dp.callback_query(F.data == "end_chat")
async def process_end_chat(callback: types.CallbackQuery):
    await callback.message.delete()
    await callback.message.answer(
        "Чат завершен. Потребуется помощь — просто напишите снова! 👋"
    )
    await callback.answer()

# Кнопка Продолжить
@dp.callback_query(F.data == "continue_flow")
@dp.message(F.text == "⬅️ Назад в меню")
@dp.business_message(F.text == "⬅️ Назад в меню")
async def process_continue(event: types.Message | types.CallbackQuery):
    text_content = "Отлично, я так и думал! 😎 Что именно вас интересует?"
    
    if isinstance(event, types.CallbackQuery):
        await event.message.delete()
        await event.message.answer(text_content, reply_markup=topics_keyboard)
        await event.answer()
    else:
        await event.answer(text_content, reply_markup=topics_keyboard)

# Тема 1: Бот под заказ
@dp.message(F.text == "🤖 Создание бота под заказ")
@dp.business_message(F.text == "🤖 Создание бота под заказ")
async def process_bot(message: types.Message):
    await message.answer(
        "Супер! 🎯 Напишите ниже максимально детально ваш вопрос по разработке бота, "
        "и я обязательно отвечу вам в ближайшее время!",
        reply_markup=back_keyboard
    )

# Тема 2: FX Funded
@dp.message(F.text == "📊 Сервер FX Funded")
@dp.business_message(F.text == "📊 Сервер FX Funded")
async def process_fx(message: types.Message):
    await message.answer(
        "Отлично! 🎯 Напишите ваш вопрос по поводу сервера FX Funded, "
        "и я отвечу вам в ближайшее время!",
        reply_markup=back_keyboard
    )

# Новая Кнопка: Переписка напрямую (Вызов вас в чат)
@dp.message(F.text == "💬 Переписка напрямую со мной")
@dp.business_message(F.text == "💬 Переписка напрямую со мной")
async def process_direct_chat(message: types.Message):
    user_info = f"@{message.from_user.username}" if message.from_user.username else f"ID {message.from_user.id}"
    
    # Отправка уведомления вам
    try:
        await bot.send_message(
            MY_CHAT_ID, 
            f"🚨 **ВЫЗОВ В ЧАТ!**\nПользователь {user_info} хочет пообщаться напрямую!"
        )
    except Exception:
        pass

    # Ответ пользователю
    await message.answer(
        "Отлично! Я передал сигнал. Подключаюсь к диалогу и отвечу вам прямо сюда в ближайшие минуты! ✍️",
        reply_markup=back_keyboard
    )

# Тема 4: Менеджер
@dp.message(F.text == "📞 Связь с менеджером")
@dp.business_message(F.text == "📞 Связь с менеджером")
async def process_manager(message: types.Message):
    await message.answer(
        f"Номер менеджера: {MY_PHONE_NUMBER}\n"
        "Ждём звонка! 📞",
        reply_markup=back_keyboard
    )

# Перехват любых прочих сообщений
@dp.message()
@dp.business_message()
async def default_fallback(message: types.Message):
    await message.answer(
        "Здравствуйте! 👋 Вы хотите со мной поговорить?",
        reply_markup=yes_keyboard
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
