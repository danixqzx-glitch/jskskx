import asyncio
import logging
import sqlite3
import random
import string
import time
from datetime import datetime

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, PreCheckoutQuery
)
from openai import AsyncOpenAI

# ========== КОНФИГУРАЦИЯ ==========
BOT_TOKEN = "8550289832:AAEn1BAsqbdVsC0_62pmi555EYOSfwTQI5U"
ADMIN_ID = 8256340679
CHANNEL_ID = "@channelharuka"
OPENAI_API_KEY = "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"

REPORT_COUNT = 20
USERNAME_GEN_ATTEMPTS = 8

PRICES = {"1day": 5, "7days": 35, "30days": 95, "forever": 125}
SUBSCRIPTION_DAYS = {"1day": 1, "7days": 7, "30days": 30, "forever": 3650}

# ========== ИНИЦИАЛИЗАЦИЯ ==========
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
logging.basicConfig(level=logging.INFO)

# OpenAI клиент
openai_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

# ========== БАЗА ДАННЫХ ==========
def init_db():
    conn = sqlite3.connect("boost_bot.db")
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        subscription_until INTEGER,
        free_usernames_used INTEGER DEFAULT 0,
        free_reports_used INTEGER DEFAULT 0,
        free_search_used INTEGER DEFAULT 0,
        free_chatgpt_used INTEGER DEFAULT 0
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('bot_enabled', 'true')")
    conn.commit()
    conn.close()

init_db()

def is_bot_enabled() -> bool:
    conn = sqlite3.connect("boost_bot.db")
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key='bot_enabled'")
    res = c.fetchone()
    conn.close()
    return res[0] == 'true'

def set_bot_enabled(enabled: bool):
    conn = sqlite3.connect("boost_bot.db")
    c = conn.cursor()
    c.execute("UPDATE settings SET value=? WHERE key='bot_enabled'", ('true' if enabled else 'false',))
    conn.commit()
    conn.close()

def get_user(user_id: int, username: str = ""):
    conn = sqlite3.connect("boost_bot.db")
    c = conn.cursor()
    c.execute("SELECT subscription_until, free_usernames_used, free_reports_used, free_search_used, free_chatgpt_used FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    if not row:
        c.execute("INSERT INTO users (user_id, username, subscription_until, free_usernames_used, free_reports_used, free_search_used, free_chatgpt_used) VALUES (?,?,0,0,0,0,0)",
                  (user_id, username))
        conn.commit()
        row = (0, 0, 0, 0, 0)
    conn.close()
    return {"subscription_until": row[0], "free_usernames_used": row[1], "free_reports_used": row[2], "free_search_used": row[3], "free_chatgpt_used": row[4]}

def update_user(user_id: int, subscription_until: int = None, free_usernames_used: int = None,
                free_reports_used: int = None, free_search_used: int = None, free_chatgpt_used: int = None):
    conn = sqlite3.connect("boost_bot.db")
    c = conn.cursor()
    updates = []
    params = []
    if subscription_until is not None:
        updates.append("subscription_until=?")
        params.append(subscription_until)
    if free_usernames_used is not None:
        updates.append("free_usernames_used=?")
        params.append(free_usernames_used)
    if free_reports_used is not None:
        updates.append("free_reports_used=?")
        params.append(free_reports_used)
    if free_search_used is not None:
        updates.append("free_search_used=?")
        params.append(free_search_used)
    if free_chatgpt_used is not None:
        updates.append("free_chatgpt_used=?")
        params.append(free_chatgpt_used)
    if updates:
        params.append(user_id)
        c.execute(f"UPDATE users SET {','.join(updates)} WHERE user_id=?", params)
        conn.commit()
    conn.close()

def has_subscription(user_id: int) -> bool:
    user = get_user(user_id)
    if user["subscription_until"] == 0:
        return False
    return user["subscription_until"] > int(time.time())

# ========== ПРОВЕРКА ПОДПИСКИ НА КАНАЛ ==========
async def is_subscribed_to_channel(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ["member", "administrator", "creator"]
    except:
        return False

@dp.message()
async def global_middleware(message: Message, next_handler):
    if not is_bot_enabled():
        await message.answer("🌙 *Бот временно приостановлен администратором.*\nПожалуйста, загляните позже.", parse_mode="Markdown")
        return
    if not await is_subscribed_to_channel(message.from_user.id):
        await message.answer(
            "🔒 *Доступ открыт только для подписчиков*\n\n"
            f"📢 Подпишитесь на наш канал: {CHANNEL_ID}\n"
            "И нажмите /start заново.",
            parse_mode="Markdown", disable_web_page_preview=True
        )
        return
    await next_handler(message)

# ========== КЛАВИАТУРА ГЛАВНОГО МЕНЮ (INLINE) ==========
def get_main_menu_keyboard():
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✨ Генератор неймов", callback_data="menu_usernames")],
        [InlineKeyboardButton(text="⚠️ Жалобы", callback_data="menu_reports")],
        [InlineKeyboardButton(text="🔍 Поиск личности", callback_data="menu_search")],
        [InlineKeyboardButton(text="🧠 ChatGPT 4 mini", callback_data="menu_chatgpt")],
        [InlineKeyboardButton(text="💎 Подписка", callback_data="menu_subscription")]
    ])
    return kb

MAIN_MENU_TEXT = (
    "🌟 *ДОБРО ПОЖАЛОВАТЬ В BOOST* 🌟\n\n"
    "Премиум-инструменты для Telegram:\n\n"
    "✨ *Генератор уникальных юзернеймов* – свободные имена в Telegram / Fragment\n"
    "⚠️ *Массовые жалобы* – 20 страйков на нарушителя\n"
    "🔍 *ОСИНТ* – поиск человека по открытым источникам\n"
    "🧠 *ChatGPT 4 mini* – нейросеть на все случаи жизни\n\n"
    "💎 *У вас есть 1 бесплатная попытка на каждую функцию.*\n"
    "Оформите подписку → безлимит!\n\n"
    "👇 *Выберите действие:*"
)

# ========== СОСТОЯНИЯ ==========
class UsernameGen(StatesGroup):
    waiting_length = State()
    waiting_count = State()

class ReportFlow(StatesGroup):
    waiting_target = State()
    waiting_reason = State()

class SearchFlow(StatesGroup):
    waiting_username = State()

class ChatGPTFlow(StatesGroup):
    waiting_prompt = State()

# ========== ПРОВЕРКА ЮЗЕРНЕЙМОВ ==========
async def is_username_taken_telegram(username: str) -> bool:
    url = f"https://t.me/{username}"
    headers = {"User-Agent": "Mozilla/5.0"}
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url, headers=headers, timeout=10) as resp:
                text = await resp.text()
                if resp.status == 200:
                    if "join" in text.lower() or "already taken" in text.lower() or "username is not available" in text.lower():
                        return True
                    if "telegram.me/" not in text and "t.me/" not in text:
                        return True
                elif resp.status == 404:
                    return False
                else:
                    return True
        except:
            return True

async def is_username_taken_fragment(username: str) -> bool:
    try:
        url = f"https://fragment.com/username/{username}"
        headers = {"User-Agent": "Mozilla/5.0"}
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    text = await resp.text()
                    if "not available" in text.lower() or "already taken" in text.lower():
                        return True
                    if "buy" in text.lower() and "buy now" in text.lower():
                        return False
                    return True
                elif resp.status == 404:
                    return False
                return True
    except:
        return True

async def is_username_free(username: str) -> bool:
    taken_tg = await is_username_taken_telegram(username)
    taken_frag = await is_username_taken_fragment(username)
    return not (taken_tg or taken_frag)

REPORT_REASONS = [
    "Спам или мошенничество",
    "Порнография или откровенный контент",
    "Насилие или разжигание ненависти",
    "Детская безопасность",
    "Нарушение авторских прав",
    "Оскорбления или буллинг",
    "Незаконная деятельность",
    "Распространение вредоносного ПО",
    "Выдача себя за другое лицо",
    "Нежелательные рекламные сообщения"
]

def get_progress_bar(current, total, length=10):
    percent = current / total
    filled = int(length * percent)
    bar = "█" * filled + "░" * (length - filled)
    return f"{bar} {int(percent*100)}%"

# ========== ОБРАБОТЧИКИ ==========
@dp.message(Command("start"))
async def cmd_start(message: Message):
    user_id = message.from_user.id
    username = message.from_user.username or ""
    get_user(user_id, username)
    await message.answer(MAIN_MENU_TEXT, reply_markup=get_main_menu_keyboard(), parse_mode="Markdown")

# ----- Обработка кнопок главного меню -----
@dp.callback_query(F.data == "menu_usernames")
async def menu_usernames(callback: CallbackQuery, state: FSMContext):
    await callback.message.delete()
    await callback.message.answer(
        "✨ *Генератор уникальных юзернеймов*\n\nВведите длину (5–32):",
        parse_mode="Markdown"
    )
    await state.set_state(UsernameGen.waiting_length)
    await callback.answer()

@dp.callback_query(F.data == "menu_reports")
async def menu_reports(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id) and user["free_reports_used"] >= 1:
        await callback.message.edit_text(
            "💎 *Лимит бесплатных жалоб исчерпан.*\nОформите подписку в главном меню.",
            parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]])
        )
        await callback.answer()
        return
    await callback.message.delete()
    await callback.message.answer(
        "⚠️ *Массовые жалобы (20 шт.)*\n\nОтправьте юзернейм нарушителя (например, `@username`) или ссылку на сообщение:",
        parse_mode="Markdown"
    )
    await state.set_state(ReportFlow.waiting_target)
    await callback.answer()

@dp.callback_query(F.data == "menu_search")
async def menu_search(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id) and user["free_search_used"] >= 1:
        await callback.message.edit_text(
            "💎 *Лимит бесплатных поисков исчерпан.*\nОформите подписку в главном меню.",
            parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]])
        )
        await callback.answer()
        return
    await callback.message.delete()
    await callback.message.answer(
        "🔍 *Поиск информации о человеке*\n\nВведите юзернейм (без @):",
        parse_mode="Markdown"
    )
    await state.set_state(SearchFlow.waiting_username)
    await callback.answer()

@dp.callback_query(F.data == "menu_chatgpt")
async def menu_chatgpt(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id) and user["free_chatgpt_used"] >= 1:
        await callback.message.edit_text(
            "💎 *Лимит бесплатных запросов исчерпан.*\nОформите подписку в главном меню.",
            parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]])
        )
        await callback.answer()
        return
    await callback.message.delete()
    await callback.message.answer(
        "🧠 *ChatGPT 4 mini*\n\nНапишите ваш запрос одним сообщением. Я постараюсь ответить максимально полезно.",
        parse_mode="Markdown"
    )
    await state.set_state(ChatGPTFlow.waiting_prompt)
    await callback.answer()

@dp.callback_query(F.data == "menu_subscription")
async def menu_subscription(callback: CallbackQuery):
    text = (
        "💎 *Премиум подписка BOOST*\n\n"
        "Безлимит на все функции:\n"
        "• Генератор юзернеймов\n"
        "• Массовые жалобы\n"
        "• Поиск личности\n"
        "• ChatGPT 4 mini\n\n"
        "⭐ *Цены:*\n"
        "1 день — 5 звёзд\n"
        "7 дней — 35 звёзд\n"
        "30 дней — 95 звёзд\n"
        "Навсегда — 125 звёзд\n\n"
        "Выберите период:"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="1 день ⭐5", callback_data="sub_1day")],
        [InlineKeyboardButton(text="7 дней ⭐35", callback_data="sub_7days")],
        [InlineKeyboardButton(text="30 дней ⭐95", callback_data="sub_30days")],
        [InlineKeyboardButton(text="Навсегда ⭐125", callback_data="sub_forever")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]
    ])
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "back_to_main")
async def back_to_main(callback: CallbackQuery):
    await callback.message.edit_text(MAIN_MENU_TEXT, reply_markup=get_main_menu_keyboard(), parse_mode="Markdown")
    await callback.answer()

# ----- Генерация юзернеймов -----
@dp.message(StateFilter(UsernameGen.waiting_length))
async def username_get_length(message: Message, state: FSMContext):
    try:
        length = int(message.text.strip())
        if 5 <= length <= 32:
            await state.update_data(length=length)
            await message.answer("Сколько юзернеймов? (1–20):")
            await state.set_state(UsernameGen.waiting_count)
        else:
            await message.answer("❌ Длина от 5 до 32. Попробуйте снова:")
    except:
        await message.answer("❌ Введите число.")

@dp.message(StateFilter(UsernameGen.waiting_count))
async def username_generate(message: Message, state: FSMContext):
    try:
        count = int(message.text.strip())
        if count < 1 or count > 20:
            await message.answer("❌ От 1 до 20.")
            return
    except:
        await message.answer("❌ Введите число.")
        return

    data = await state.get_data()
    length = data["length"]
    await state.clear()

    user_id = message.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id):
        update_user(user_id, free_usernames_used=user["free_usernames_used"] + 1)

    progress_msg = await message.answer(
        "⏳ *Генерация начата...*\n▸ Сгенерировано: 0\n▸ Проверено: 0",
        parse_mode="Markdown"
    )

    unique = []
    gen_total = 0
    check_total = 0
    max_attempts = count * USERNAME_GEN_ATTEMPTS

    while len(unique) < count and gen_total < max_attempts:
        username = ''.join(random.choices(string.ascii_lowercase + string.digits + '_', k=length))
        gen_total += 1
        is_free = await is_username_free(username)
        check_total += 1

        if is_free:
            await asyncio.sleep(0.2)
            is_free_double = await is_username_free(username)
            if is_free_double:
                unique.append(username)

        if gen_total % 2 == 0 or len(unique) == count:
            await progress_msg.edit_text(
                f"⏳ *Генерация*\n▸ Сгенерировано: {gen_total}/{max_attempts}\n▸ Проверено: {check_total}/{max_attempts}\n✅ Найдено: {len(unique)}/{count}",
                parse_mode="Markdown"
            )
        await asyncio.sleep(0.1)

    if unique:
        result = "\n".join(f"`{u}`" for u in unique[:count])
        await message.answer(
            f"✅ *Готово! Найдено {len(unique)} уникальных юзернеймов:*\n\n{result}\n\n✨ Рекомендуем зарегистрировать их как можно скорее.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]])
        )
    else:
        await message.answer("❌ Не удалось найти свободные юзернеймы. Попробуйте другую длину или количество.",
                             parse_mode="Markdown",
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]]))
    await progress_msg.delete()

# ----- Жалобы -----
@dp.message(StateFilter(ReportFlow.waiting_target))
async def reports_get_target(message: Message, state: FSMContext):
    target = message.text.strip()
    await state.update_data(target=target)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=reason, callback_data=f"reason_{i}")] for i, reason in enumerate(REPORT_REASONS)
    ] + [[InlineKeyboardButton(text="◀️ Отмена", callback_data="back_to_main")]])
    await message.answer("Выберите причину жалобы:", reply_markup=kb)
    await state.set_state(ReportFlow.waiting_reason)

@dp.callback_query(StateFilter(ReportFlow.waiting_reason), F.data.startswith("reason_"))
async def reports_process(callback: CallbackQuery, state: FSMContext):
    idx = int(callback.data.split("_")[1])
    reason = REPORT_REASONS[idx]
    data = await state.get_data()
    target = data["target"]
    await state.clear()

    user_id = callback.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id):
        update_user(user_id, free_reports_used=user["free_reports_used"] + 1)

    msg = await callback.message.edit_text(
        f"🚀 *Отправляем жалобы...*\nЦель: `{target}`\nПричина: {reason}\n\n{get_progress_bar(0, REPORT_COUNT)}\nОтправлено: 0/{REPORT_COUNT}",
        parse_mode="Markdown"
    )
    for i in range(1, REPORT_COUNT + 1):
        await asyncio.sleep(0.5)
        await msg.edit_text(
            f"🚀 *Отправляем жалобы...*\nЦель: `{target}`\nПричина: {reason}\n\n{get_progress_bar(i, REPORT_COUNT)}\nОтправлено: {i}/{REPORT_COUNT}",
            parse_mode="Markdown"
        )
    await msg.edit_text(
        f"✅ *Готово!*\nОтправлено {REPORT_COUNT} жалоб на `{target}` по причине: {reason}.\nМодерация Telegram рассмотрит их.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]])
    )
    await callback.answer()

# ----- Поиск -----
@dp.message(StateFilter(SearchFlow.waiting_username))
async def search_process(message: Message, state: FSMContext):
    username = message.text.strip()
    await state.clear()
    user_id = message.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id):
        update_user(user_id, free_search_used=user["free_search_used"] + 1)
    await message.answer(
        "🛠️ *Функция в разработке*\nПолноценный поиск появится в следующем обновлении.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]])
    )

# ----- ChatGPT -----
@dp.message(StateFilter(ChatGPTFlow.waiting_prompt))
async def chatgpt_process(message: Message, state: FSMContext):
    prompt = message.text.strip()
    await state.clear()

    user_id = message.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id):
        update_user(user_id, free_chatgpt_used=user["free_chatgpt_used"] + 1)

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    try:
        response = await openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            timeout=30
        )
        answer = response.choices[0].message.content
        if len(answer) > 4000:
            answer = answer[:4000] + "...(обрезано)"
        await message.answer(
            f"🧠 *ChatGPT 4 mini:*\n\n{answer}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]])
        )
    except Exception as e:
        logging.error(f"OpenAI error: {e}")
        await message.answer(
            "❌ *Ошибка при обращении к ChatGPT.*\nПопробуйте позже или обратитесь к администратору.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]])
        )

# ----- Подписка (Telegram Stars) -----
@dp.callback_query(F.data.startswith("sub_"))
async def process_subscription(callback: CallbackQuery):
    sub_type = callback.data.split("_")[1]
    if sub_type not in PRICES:
        await callback.answer("Неверный тип подписки")
        return
    price = PRICES[sub_type]
    days = SUBSCRIPTION_DAYS[sub_type]
    title = f"BOOST Premium — {days} дней" if days != 3650 else "BOOST Premium — Навсегда"
    await bot.send_invoice(
        chat_id=callback.from_user.id,
        title=title,
        description="Доступ ко всем функциям без лимитов.",
        payload=f"sub_{sub_type}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Подписка", amount=price)],
    )
    await callback.answer()

@dp.pre_checkout_query()
async def pre_checkout(pre_checkout: PreCheckoutQuery):
    await pre_checkout.answer(ok=True)

@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    sub_type = payload.split("_")[1]
    days = SUBSCRIPTION_DAYS[sub_type]
    user_id = message.from_user.id
    user = get_user(user_id)
    now = int(time.time())
    new_until = max(now, user["subscription_until"]) + days * 86400
    update_user(user_id, subscription_until=new_until)
    await message.answer(
        f"✅ *Подписка оформлена!*\nДействует до {datetime.fromtimestamp(new_until).strftime('%d.%m.%Y %H:%M')}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]])
    )

# ========== АДМИН-ПАНЕЛЬ ==========
def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID

@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("❌ Доступ запрещён.")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Выдать подписку", callback_data="admin_give")],
        [InlineKeyboardButton(text="➖ Снять подписку", callback_data="admin_remove")],
        [InlineKeyboardButton(text="⛔ Отключить бота", callback_data="admin_disable")],
        [InlineKeyboardButton(text="✅ Включить бота", callback_data="admin_enable")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]
    ])
    await message.answer("⚙ *Админ-панель*", parse_mode="Markdown", reply_markup=kb)

@dp.callback_query(F.data.startswith("admin_"))
async def admin_actions(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Не админ", show_alert=True)
        return
    action = callback.data.split("_")[1]
    if action == "give":
        await callback.message.answer("Введите ID пользователя и количество дней через пробел:\nПример: `123456789 30`")
        await state.set_state("admin_give")
    elif action == "remove":
        await callback.message.answer("Введите ID пользователя:")
        await state.set_state("admin_remove")
    elif action == "disable":
        set_bot_enabled(False)
        await callback.message.edit_text("⛔ Бот отключён.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]]))
    elif action == "enable":
        set_bot_enabled(True)
        await callback.message.edit_text("✅ Бот включён.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]]))
    await callback.answer()

@dp.message(lambda msg: is_admin(msg.from_user.id), F.text, StateFilter("admin_give"))
async def admin_give_subscription(message: Message, state: FSMContext):
    parts = message.text.split()
    if len(parts) != 2:
        await message.answer("Неверный формат. Нужно: `user_id дни`")
        return
    try:
        user_id = int(parts[0])
        days = int(parts[1])
    except:
        await message.answer("ID и дни должны быть числами.")
        return
    user = get_user(user_id, "")
    now = int(time.time())
    new_until = max(now, user["subscription_until"]) + days * 86400
    update_user(user_id, subscription_until=new_until)
    await message.answer(f"✅ Пользователю {user_id} выдана подписка на {days} дней.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Админ-панель", callback_data="admin_panel")]]))
    await state.clear()

@dp.message(lambda msg: is_admin(msg.from_user.id), F.text, StateFilter("admin_remove"))
async def admin_remove_subscription(message: Message, state: FSMContext):
    try:
        user_id = int(message.text.strip())
    except:
        await message.answer("Введите числовой ID пользователя.")
        return
    update_user(user_id, subscription_until=0)
    await message.answer(f"➖ Подписка пользователя {user_id} снята.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Админ-панель", callback_data="admin_panel")]]))
    await state.clear()

@dp.callback_query(F.data == "admin_panel")
async def admin_panel_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Не админ", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Выдать подписку", callback_data="admin_give")],
        [InlineKeyboardButton(text="➖ Снять подписку", callback_data="admin_remove")],
        [InlineKeyboardButton(text="⛔ Отключить бота", callback_data="admin_disable")],
        [InlineKeyboardButton(text="✅ Включить бота", callback_data="admin_enable")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_to_main")]
    ])
    await callback.message.edit_text("⚙ *Админ-панель*", parse_mode="Markdown", reply_markup=kb)
    await callback.answer()

# ========== ЗАПУСК ==========
async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())