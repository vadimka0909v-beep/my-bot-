import os
import asyncio
import logging
from html import escape

from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

from aiohttp import web


# =========================================================
# LOGGING
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

logger = logging.getLogger("business_bot")


# =========================================================
# CONFIG
# =========================================================

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError(
        "❌ ОШИБКА: Не задана переменная окружения BOT_TOKEN на сервере!"
    )

# ID владельца Telegram
MY_CHAT_ID = 8980459481

MY_PHONE_NUMBER = "+380632873008"

DISCORD_LINK = "https://discord.gg/your_link_here"

# Пароль
SECRET_PASSWORD = "qwerty17"


# =========================================================
# BOT
# =========================================================

bot = Bot(token=TOKEN)

dp = Dispatcher(storage=MemoryStorage())


# =========================================================
# STATES / ACTIVE CHATS
# =========================================================

class AuthState(StatesGroup):
    waiting_for_key = State()


# Приветствие уже отправлялось пользователю
welcomed_business_users = set()

# Пользователи, с которыми включён прямой чат
#
# Ключ:
# (business_connection_id, chat_id)
#
active_direct_chats = set()


# =========================================================
# HELPERS
# =========================================================

def get_business_id(message: types.Message):
    return getattr(message, "business_connection_id", None)


def get_business_key(message: types.Message):
    return (
        get_business_id(message),
        message.chat.id
    )


def is_owner(message: types.Message) -> bool:
    """
    Определяем владельца.

    Основной надёжный способ — Telegram user ID.
    """

    if not message.from_user:
        return False

    return message.from_user.id == MY_CHAT_ID


async def business_send(
    message: types.Message,
    text: str,
    reply_markup=None
):
    """
    Унифицированная отправка сообщения.
    Если это Business message — автоматически используем
    business_connection_id.
    """

    biz_id = get_business_id(message)

    return await bot.send_message(
        chat_id=message.chat.id,
        text=text,
        reply_markup=reply_markup,
        business_connection_id=biz_id,
        parse_mode="HTML"
    )


async def safe_callback_answer(
    cb: types.CallbackQuery,
    text: str = None,
    show_alert: bool = False
):
    """
    Telegram ждёт подтверждение callback.

    Если cb.answer() не вызвать, кнопка может визуально
    зависнуть после нажатия.
    """

    try:
        await cb.answer(
            text=text,
            show_alert=show_alert
        )
    except Exception as e:
        logger.warning(
            "Не удалось подтвердить callback %s: %s",
            cb.id,
            e
        )


async def safe_edit(
    cb: types.CallbackQuery,
    text: str,
    reply_markup=None
):
    """
    Безопасное редактирование сообщения.

    Сначала обязательно закрываем callback,
    после этого редактируем сообщение.

    Если редактирование не удалось — отправляем новое.
    """

    await safe_callback_answer(cb)

    if not cb.message:
        return

    biz_id = get_business_id(cb.message)

    try:

        if biz_id:

            await bot.edit_message_text(
                chat_id=cb.message.chat.id,
                message_id=cb.message.message_id,
                text=text,
                reply_markup=reply_markup,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )

        else:

            await cb.message.edit_text(
                text=text,
                reply_markup=reply_markup,
                parse_mode="HTML"
            )

    except Exception as e:

        logger.warning(
            "Не удалось отредактировать сообщение %s: %s",
            cb.message.message_id,
            e
        )

        # Если текст уже такой же — Telegram может вернуть ошибку.
        # В таком случае пробуем отправить новое сообщение.

        try:

            await bot.send_message(
                chat_id=cb.message.chat.id,
                text=text,
                reply_markup=reply_markup,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )

        except Exception as send_error:

            logger.error(
                "Не удалось отправить fallback-сообщение: %s",
                send_error
            )


async def notify_owner(text: str):
    """
    Уведомление владельца.
    """

    try:

        await bot.send_message(
            chat_id=MY_CHAT_ID,
            text=text,
            parse_mode="HTML"
        )

    except Exception as e:

        logger.error(
            "Ошибка уведомления владельца: %s",
            e
        )


# =========================================================
# KEYBOARDS
# =========================================================

start_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🟢 Да",
                callback_data="yes_start"
            ),
            InlineKeyboardButton(
                text="🟢 Дааа 😏",
                callback_data="yes_start"
            )
        ]
    ]
)


continue_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="⚡️ Продолжить",
                callback_data="continue_flow"
            ),
            InlineKeyboardButton(
                text="❌ Завершить чат",
                callback_data="end_chat"
            )
        ]
    ]
)


topics_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🤖 Бот под заказ [🔥 Популярное]",
                callback_data="topic_bot"
            )
        ],
        [
            InlineKeyboardButton(
                text="📊 Сервер FX Funded [🟢 Онлайн]",
                callback_data="topic_fx"
            )
        ],
        [
            InlineKeyboardButton(
                text="💬 Связь напрямую [⚡️ Быстрый ответ]",
                callback_data="topic_direct"
            )
        ],
        [
            InlineKeyboardButton(
                text="📞 Связь с менеджером [⏳ Ожидание]",
                callback_data="topic_manager"
            )
        ],
        [
            InlineKeyboardButton(
                text="❌ Завершить диалог",
                callback_data="end_chat"
            )
        ]
    ]
)


fx_menu_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="⚡️ Интересует доступ к серверу",
                callback_data="fx_request"
            )
        ],
        [
            InlineKeyboardButton(
                text="🗝 Прямой вход",
                callback_data="fx_direct_login"
            )
        ],
        [
            InlineKeyboardButton(
                text="🏠 Главное меню",
                callback_data="continue_flow"
            )
        ]
    ]
)


fx_auth_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data="topic_fx"
            )
        ],
        [
            InlineKeyboardButton(
                text="🏠 Главное меню",
                callback_data="continue_flow"
            )
        ]
    ]
)


fx_retry_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🔄 Попробовать снова",
                callback_data="fx_direct_login"
            )
        ],
        [
            InlineKeyboardButton(
                text="📞 Связь с менеджером",
                callback_data="topic_manager"
            )
        ],
        [
            InlineKeyboardButton(
                text="🏠 Главное меню",
                callback_data="continue_flow"
            )
        ]
    ]
)


discord_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="👾 Войти в Discord",
                url=DISCORD_LINK
            )
        ],
        [
            InlineKeyboardButton(
                text="🏠 Главное меню",
                callback_data="continue_flow"
            )
        ]
    ]
)


back_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🏠 Главное меню",
                callback_data="continue_flow"
            )
        ]
    ]
)


# =========================================================
# PASSWORD HANDLER
# =========================================================

async def process_password_input(
    message: types.Message,
    state: FSMContext
) -> bool:

    try:

        current_state = await state.get_state()

        if current_state != AuthState.waiting_for_key.state:
            return False

        user_input = (
            message.text.strip()
            if message.text
            else ""
        )

        logger.info(
            "Получен ввод пароля от chat_id=%s",
            message.chat.id
        )

        # Сбрасываем состояние после попытки
        await state.clear()

        # -------------------------------------------------
        # CORRECT PASSWORD
        # -------------------------------------------------

        if user_input == SECRET_PASSWORD:

            await business_send(
                message,
                "🎉 <b>ДОСТУП ПОДТВЕРЖДЁН!</b>\n\n"
                "Персональная ссылка активирована:",
                discord_keyboard
            )

            return True

        # -------------------------------------------------
        # WRONG PASSWORD
        # -------------------------------------------------

        await business_send(
            message,
            "❌ <b>ОШИБКА ДОСТУПА</b>\n\n"
            "Неверный пароль.",
            fx_retry_keyboard
        )

        return True

    except Exception as e:

        logger.exception(
            "Ошибка обработки пароля: %s",
            e
        )

        return True


# =========================================================
# NORMAL BOT CHAT
# =========================================================

async def send_welcome(
    message: types.Message,
    state: FSMContext
):

    try:

        # Сначала проверяем состояние пароля
        handled = await process_password_input(
            message,
            state
        )

        if handled:
            return

        await message.answer(
            "Здравствуйте! 👋 Вы хотите со мной поговорить?",
            reply_markup=start_inline_keyboard
        )

    except Exception as e:

        logger.exception(
            "Ошибка send_welcome: %s",
            e
        )


# =========================================================
# BUSINESS MESSAGE
# =========================================================

async def handle_business_message(
    message: types.Message,
    state: FSMContext
):

    try:

        biz_id = get_business_id(message)

        clean_text = (
            message.text.strip().lower()
            if message.text
            else ""
        )

        owner = is_owner(message)

        key = get_business_key(message)

        logger.info(
            "BUSINESS MESSAGE | chat=%s | biz=%s | owner=%s | text=%r",
            message.chat.id,
            biz_id,
            owner,
            message.text
        )

        # =================================================
        # PASSWORD
        # ВАЖНО: это должно быть ДО автоматического
        # приветствия.
        # =================================================

        if not owner:

            handled = await process_password_input(
                message,
                state
            )

            if handled:
                return

        # =================================================
        # OWNER LEAVES DIRECT CHAT
        # =================================================

        if owner and clean_text in [
            "*",
            "stop",
            "off",
            ".off",
            "/stop"
        ]:

            if key in active_direct_chats:

                active_direct_chats.discard(key)

                logger.info(
                    "OWNER EXIT DIRECT CHAT: %s",
                    key
                )

                sent = await bot.send_message(
                    chat_id=message.chat.id,
                    text=(
                        "🔴 <b>Я покинул чат.</b>\n\n"
                        "Автоматический режим снова включён."
                    ),
                    reply_markup=back_inline_keyboard,
                    business_connection_id=biz_id,
                    parse_mode="HTML"
                )

                # Пытаемся закрепить сообщение
                try:

                    await bot.pin_chat_message(
                        chat_id=message.chat.id,
                        message_id=sent.message_id,
                        business_connection_id=biz_id,
                        disable_notification=True
                    )

                except Exception as pin_error:

                    logger.warning(
                        "Не удалось закрепить сообщение: %s",
                        pin_error
                    )

            return

        # =================================================
        # DIRECT CHAT ACTIVE
        # =================================================

        if not owner and key in active_direct_chats:

            logger.info(
                "DIRECT CHAT ACTIVE: bot молчит | %s",
                key
            )

            return

        # =================================================
        # AUTOMATIC WELCOME
        # =================================================

        if not owner and message.chat.id not in welcomed_business_users:

            welcomed_business_users.add(
                message.chat.id
            )

            await bot.send_message(
                chat_id=message.chat.id,
                text="Здравствуйте! 👋 Вы хотите со мной поговорить?",
                reply_markup=start_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )

    except Exception as e:

        logger.exception(
            "Ошибка handle_business_message: %s",
            e
        )


# =========================================================
# CALLBACKS
# =========================================================

@dp.callback_query(F.data == "yes_start")
async def process_yes(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        await safe_edit(
            cb,
            "⚡️ <b>Авторизация сессии...</b>\n\n"
            "Соединение установлено.",
            continue_inline_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка. Попробуйте ещё раз.",
            True
        )

        logger.exception(
            "Ошибка process_yes: %s",
            e
        )


@dp.callback_query(F.data == "continue_flow")
async def process_continue(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        await safe_edit(
            cb,
            "📋 <b>Выберите интересующий раздел:</b>",
            topics_inline_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка. Попробуйте ещё раз.",
            True
        )

        logger.exception(
            "Ошибка process_continue: %s",
            e
        )


@dp.callback_query(F.data == "topic_bot")
async def process_bot(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        await safe_edit(
            cb,
            "🤖 <b>Бот под заказ</b>\n\n"
            "Напишите, какой бот вам нужен, "
            "и я передам информацию.",
            back_inline_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка. Попробуйте ещё раз.",
            True
        )

        logger.exception(
            "Ошибка process_bot: %s",
            e
        )


@dp.callback_query(F.data == "topic_fx")
async def process_fx(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        await safe_edit(
            cb,
            "📊 <b>FX Funded Server</b>\n\n"
            "Выберите нужный вариант:",
            fx_menu_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка. Попробуйте ещё раз.",
            True
        )

        logger.exception(
            "Ошибка process_fx: %s",
            e
        )


@dp.callback_query(F.data == "fx_request")
async def process_fx_request(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        if cb.from_user:

            username = (
                f"@{escape(cb.from_user.username)}"
                if cb.from_user.username
                else "без username"
            )

            name = escape(
                cb.from_user.full_name
                or "Без имени"
            )

            await notify_owner(
                "📊 <b>Новая заявка FX Funded</b>\n\n"
                f"👤 {name}\n"
                f"🔗 {username}\n"
                f"🆔 <code>{cb.from_user.id}</code>"
            )

        await safe_edit(
            cb,
            "✅ <b>Заявка отправлена.</b>\n\n"
            "Я передал информацию менеджеру. "
            "С вами свяжутся.",
            back_inline_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка отправки заявки.",
            True
        )

        logger.exception(
            "Ошибка process_fx_request: %s",
            e
        )


@dp.callback_query(F.data == "fx_direct_login")
async def process_fx_direct_login(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        # ВАЖНО:
        # Состояние устанавливается именно для пользователя,
        # который нажал кнопку.

        await state.set_state(
            AuthState.waiting_for_key
        )

        logger.info(
            "PASSWORD STATE SET | user=%s",
            cb.from_user.id if cb.from_user else None
        )

        await safe_edit(
            cb,
            "🗝 <b>Прямой вход</b>\n\n"
            "Введите секретный пароль:",
            fx_auth_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Не удалось открыть авторизацию.",
            True
        )

        logger.exception(
            "Ошибка process_fx_direct_login: %s",
            e
        )


@dp.callback_query(F.data == "topic_direct")
async def process_direct_chat(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        if not cb.message:
            return

        biz_id = get_business_id(cb.message)

        key = (
            biz_id,
            cb.message.chat.id
        )

        # Включаем прямой чат
        active_direct_chats.add(key)

        welcomed_business_users.add(
            cb.message.chat.id
        )

        logger.info(
            "DIRECT CHAT STARTED: %s",
            key
        )

        # Уведомляем владельца
        if cb.from_user:

            username = (
                f"@{escape(cb.from_user.username)}"
                if cb.from_user.username
                else "без username"
            )

            name = escape(
                cb.from_user.full_name
                or "Без имени"
            )

            await notify_owner(
                "🟢 <b>Пользователь запросил прямой контакт</b>\n\n"
                f"👤 {name}\n"
                f"🔗 {username}\n"
                f"🆔 <code>{cb.from_user.id}</code>\n\n"
                "Теперь бот не вмешивается в этот чат.\n"
                "Для выхода отправь в этом Business-чате: <code>*</code>"
            )

        # Закрываем кнопку
        await safe_callback_answer(cb)

        # Отправляем сообщение пользователю
        sent = await bot.send_message(
            chat_id=cb.message.chat.id,
            text=(
                "🟢 <b>Я подключился к чату.</b>\n\n"
                "Теперь можете писать мне напрямую.\n"
                "Автоматические сообщения бота отключены."
            ),
            business_connection_id=biz_id,
            parse_mode="HTML"
        )

        # Пытаемся закрепить сообщение
        try:

            await bot.pin_chat_message(
                chat_id=cb.message.chat.id,
                message_id=sent.message_id,
                business_connection_id=biz_id,
                disable_notification=True
            )

        except Exception as pin_error:

            logger.warning(
                "Не удалось закрепить сообщение direct chat: %s",
                pin_error
            )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Не удалось включить прямой чат.",
            True
        )

        logger.exception(
            "Ошибка process_direct_chat: %s",
            e
        )


@dp.callback_query(F.data == "topic_manager")
async def process_manager(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        await safe_edit(
            cb,
            "📞 <b>Связь с менеджером</b>\n\n"
            f"Телефон: <code>{escape(MY_PHONE_NUMBER)}</code>\n\n"
            "Свяжитесь с менеджером напрямую.",
            back_inline_keyboard
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка. Попробуйте ещё раз.",
            True
        )

        logger.exception(
            "Ошибка process_manager: %s",
            e
        )


@dp.callback_query(F.data == "end_chat")
async def process_end_chat(
    cb: types.CallbackQuery,
    state: FSMContext
):

    try:

        await state.clear()

        if cb.message:

            key = get_business_key(cb.message)

            active_direct_chats.discard(key)

            welcomed_business_users.discard(
                cb.message.chat.id
            )

        await safe_edit(
            cb,
            "🔴 <b>Диалог завершён.</b>\n\n"
            "Если захотите обратиться снова — "
            "просто напишите сообщение.",
            None
        )

    except Exception as e:

        await safe_callback_answer(
            cb,
            "Ошибка завершения диалога.",
            True
        )

        logger.exception(
            "Ошибка process_end_chat: %s",
            e
        )


# =========================================================
# FALLBACK CALLBACK HANDLER
# =========================================================

@dp.callback_query()
async def unknown_callback(
    cb: types.CallbackQuery
):

    """
    Если по какой-то причине пришёл неизвестный callback,
    Telegram всё равно получит answer и кнопка не будет
    бесконечно зависать.
    """

    try:

        logger.warning(
            "Неизвестный callback: %s",
            cb.data
        )

        await cb.answer(
            "Эта кнопка больше не активна.",
            show_alert=True
        )

    except Exception as e:

        logger.error(
            "Ошибка unknown_callback: %s",
            e
        )


# =========================================================
# ERROR HANDLER
# =========================================================

@dp.errors()
async def global_error_handler(
    event: types.ErrorEvent
):

    logger.exception(
        "GLOBAL AIROGRAM ERROR: %s",
        event.exception
    )


# =========================================================
# HTTP SERVER FOR RENDER
# =========================================================

async def health(request):
    return web.Response(
        text="OK"
    )


async def start_web_server():

    app = web.Application()

    app.router.add_get(
        "/",
        health
    )

    app.router.add_get(
        "/health",
        health
    )

    port = int(
        os.getenv("PORT", "10000")
    )

    runner = web.AppRunner(app)

    await runner.setup()

    site = web.TCPSite(
        runner,
        "0.0.0.0",
        port
    )

    await site.start()

    logger.info(
        "Web server started on port %s",
        port
    )


# =========================================================
# POLLING WITH AUTO RESTART
# =========================================================

async def start_bot_polling():

    while True:

        try:

            logger.info(
                "Запуск Telegram polling..."
            )

            await bot.delete_webhook(
                drop_pending_updates=False
            )

            await dp.start_polling(
                bot,
                allowed_updates=[
                    "message",
                    "business_message",
                    "callback_query"
                ],
                handle_signals=False
            )

        except asyncio.CancelledError:

            logger.info(
                "Polling остановлен."
            )

            raise

        except Exception as e:

            logger.exception(
                "Polling упал/оборвался: %s",
                e
            )

            logger.info(
                "Перезапуск polling через 5 секунд..."
            )

            await asyncio.sleep(5)


# =========================================================
# MAIN
# =========================================================

async def main():

    logger.info(
        "========================================"
    )

    logger.info(
        "Business Bot запускается..."
    )

    logger.info(
        "========================================"
    )

    await asyncio.gather(
        start_web_server(),
        start_bot_polling()
    )


# =========================================================
# START
# =========================================================

if __name__ == "__main__":

    try:

        asyncio.run(
            main()
        )

    except KeyboardInterrupt:

        logger.info(
            "Бот остановлен пользователем."
        )

    except Exception as e:

        logger.exception(
            "Критическая ошибка приложения: %s",
            e
        )
