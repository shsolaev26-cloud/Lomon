import asyncio
import json
import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, Optional
import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup, LabeledPrice, PreCheckoutQuery
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

BOT_TOKEN = "8411213516:AAHVrg5dOBZk9r_W-33jkZ3LvpTUthC5Psg"
CRYPTO_BOT_TOKEN = "424991:AAWU0MzDeM5Mt1yqbKr9Ff3S5JQYtAr1s7x"
ADMIN_ID = 5490348482

USD_TO_RUB = 75.0
RUB_TO_USD_RATE = 0.013
STARS_RATE = 1
ITEMS_PER_PAGE = 6

FILES = {
    "users": "users.json",
    "sales": "sales.json",
    "promo": "promo.json",
    "tickets": "tickets.json",
    "logs": "logs.json"
}

COUNTRIES = [
    {"id": "us", "name": "🇺🇸 США", "price": 75},
    {"id": "mm", "name": "🇲🇲 Мьянма", "price": 50},
    {"id": "in", "name": "🇮🇳 Индия", "price": 50},
    {"id": "ru", "name": "🇷🇺 Россия", "price": 280},
    {"id": "uz", "name": "🇺🇿 Узбекистан", "price": 200},
    {"id": "tr", "name": "🇹🇷 Турция", "price": 350},
    {"id": "id", "name": "🇮🇩 Индонезия", "price": 45},
    {"id": "ng", "name": "🇳🇬 Нигерия", "price": 55},
    {"id": "ca", "name": "🇨🇦 Канада", "price": 65},
    {"id": "co", "name": "🇨🇴 Колумбия", "price": 85},
    {"id": "br", "name": "🇧🇷 Бразилия", "price": 100},
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

class JSONDatabase:
    def __init__(self):
        self.locks = {key: asyncio.Lock() for key in FILES}
        self.data = {key: {} if key not in ["logs", "sales", "tickets"] else [] for key in FILES}
        self.ensure_files_exist()
        self.load_all()

    def ensure_files_exist(self):
        for key, filename in FILES.items():
            if not os.path.exists(filename):
                default_data = [] if key in ["logs", "sales", "tickets"] else {}
                with open(filename, "w", encoding="utf-8") as f:
                    json.dump(default_data, f, ensure_ascii=False, indent=4)

    def load_all(self):
        for key, filename in FILES.items():
            try:
                with open(filename, "r", encoding="utf-8") as f:
                    self.data[key] = json.load(f)
            except Exception as e:
                logger.error(f"Error loading {filename}: {e}")

    async def save(self, key: str):
        async with self.locks[key]:
            try:
                with open(FILES[key], "w", encoding="utf-8") as f:
                    json.dump(self.data[key], f, ensure_ascii=False, indent=4)
            except Exception as e:
                logger.error(f"Error saving {FILES[key]}: {e}")

    async def get_user(self, user_id: int) -> dict:
        return self.data["users"].get(str(user_id))

    async def add_user(self, user_id: int, username: str, referrer_id: int = None):
        user_id_str = str(user_id)
        if user_id_str not in self.data["users"]:
            self.data["users"][user_id_str] = {
                "user_id": user_id,
                "username": username or "Unknown",
                "balance": 0.0,
                "register_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "purchases_count": 0,
                "total_spent": 0.0,
                "used_promocodes": [],
                "referrer_id": referrer_id,
                "is_banned": False
            }
            await self.save("users")

    async def update_balance(self, user_id: int, amount: float):
        user_id_str = str(user_id)
        if user_id_str in self.data["users"]:
            self.data["users"][user_id_str]["balance"] += amount
            await self.save("users")

    async def log_action(self, user_id: str, action: str):
        self.data["logs"].append({
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "user_id": str(user_id),
            "action": action
        })
        await self.save("logs")

    async def add_sale(self, order_id: str, user_id: int, country_id: str, price: float):
        self.data["sales"].append({
            "order_id": order_id,
            "user_id": user_id,
            "country": country_id,
            "number": None,
            "sms_code": None,
            "password": None,
            "price": price,
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "pending"
        })
        user_id_str = str(user_id)
        self.data["users"][user_id_str]["purchases_count"] += 1
        self.data["users"][user_id_str]["total_spent"] += price
        await self.save("sales")
        await self.save("users")

    def get_sale(self, order_id: str):
        for sale in self.data["sales"]:
            if sale["order_id"] == order_id:
                return sale
        return None

db = JSONDatabase()

class CryptoBotAPI:
    def __init__(self, token: str):
        self.token = token
        self.base_url = "https://pay.crypt.bot/api/"
        self.headers = {"Crypto-Pay-API-Token": self.token}

    async def create_invoice(self, amount_usd: float) -> Optional[dict]:
        async with aiohttp.ClientSession() as session:
            try:
                payload = {"asset": "USDT", "amount": str(amount_usd), "description": "Пополнение баланса Samurai Shop"}
                async with session.post(f"{self.base_url}createInvoice", headers=self.headers, json=payload) as response:
                    res = await response.json()
                    return res["result"] if res.get("ok") else None
            except Exception:
                return None

    async def get_invoices(self, invoice_ids: str) -> Optional[dict]:
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(f"{self.base_url}getInvoices?invoice_ids={invoice_ids}", headers=self.headers) as response:
                    res = await response.json()
                    return res["result"]["items"][0] if res.get("ok") else None
            except Exception:
                return None

cryptobot = CryptoBotAPI(CRYPTO_BOT_TOKEN)

class CatalogCB(CallbackData, prefix="cat"):
    action: str
    page: int
    sort: str
    country_id: str = ""

class BuyCB(CallbackData, prefix="buy"):
    country_id: str

class AdminOrderCB(CallbackData, prefix="adm_ord"):
    action: str
    order_id: str
    user_id: int

class PaymentCB(CallbackData, prefix="pay"):
    method: str

class CheckCryptoCB(CallbackData, prefix="chk_cryp"):
    invoice_id: int
    amount_rub: float

class SupportCB(CallbackData, prefix="sup"):
    action: str
    ticket_id: str
    user_id: int

class States(StatesGroup):
    waiting_for_promo = State()
    waiting_for_deposit_amount = State()
    waiting_for_support_msg = State()
    waiting_for_admin_pass = State()
    waiting_for_broadcast = State()
    waiting_for_promo_name = State()
    waiting_for_promo_amount = State()
    waiting_for_promo_uses = State()
    waiting_for_balance_user = State()
    waiting_for_balance_amount = State()
    waiting_for_ban_user = State()
    waiting_for_unban_user = State()
    waiting_for_user_info = State()
    waiting_for_country_data = State()
    admin_giving_number = State()
    admin_giving_sms = State()
    admin_giving_password = State()
    admin_replying_support = State()

def main_menu_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🛒 Купить номер"), KeyboardButton(text="👤 Профиль")],
            [KeyboardButton(text="💳 Пополнить баланс"), KeyboardButton(text="🎁 Промокод")],
            [KeyboardButton(text="📞 Поддержка"), KeyboardButton(text="ℹ️ Информация")]
        ],
        resize_keyboard=True
    )

def profile_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📜 История покупок", callback_data="history")],
        [InlineKeyboardButton(text="🎁 Ввести промокод", callback_data="enter_promo")],
        [InlineKeyboardButton(text="💰 Топ пользователей", callback_data="top_users")],
    ])

def payment_methods_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 CryptoBot (USDT)", callback_data=PaymentCB(method="crypto").pack())],
        [InlineKeyboardButton(text="⭐ Telegram Stars", callback_data=PaymentCB(method="stars").pack())],
    ])

def stars_amounts_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="50₽ (Зачислится 40₽)", callback_data="stars_50")],
        [InlineKeyboardButton(text="100₽ (Зачислится 80₽)", callback_data="stars_100")],
        [InlineKeyboardButton(text="500₽ (Зачислится 400₽)", callback_data="stars_500")],
        [InlineKeyboardButton(text="1000₽ (Зачислится 800₽)", callback_data="stars_1000")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_action")]
    ])

def cancel_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_action")]])

def get_catalog_kb(page: int = 0, sort: str = "default"):
    sorted_countries = COUNTRIES.copy()
    if sort == "price_asc":
        sorted_countries.sort(key=lambda x: x["price"])
    elif sort == "price_desc":
        sorted_countries.sort(key=lambda x: x["price"], reverse=True)
    start_idx = page * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    current_items = sorted_countries[start_idx:end_idx]
    kb = InlineKeyboardMarkup(inline_keyboard=[])
    for item in current_items:
        kb.inline_keyboard.append([InlineKeyboardButton(text=f"{item['name']} — {item['price']}₽", callback_data=CatalogCB(action="select", page=page, sort=sort, country_id=item['id']).pack())])
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=CatalogCB(action="page", page=page-1, sort=sort).pack()))
    if end_idx < len(sorted_countries):
        nav_row.append(InlineKeyboardButton(text="➡️ Вперёд", callback_data=CatalogCB(action="page", page=page+1, sort=sort).pack()))
    if nav_row:
        kb.inline_keyboard.append(nav_row)
    next_sort = "price_asc" if sort == "default" else "price_desc" if sort == "price_asc" else "default"
    sort_text = "💰 Сорт: Умолчание" if sort == "default" else "💰 Сорт: Дешевле" if sort == "price_asc" else "💰 Сорт: Дороже"
    kb.inline_keyboard.append([InlineKeyboardButton(text=sort_text, callback_data=CatalogCB(action="sort", page=0, sort=next_sort).pack())])
    return kb

def admin_order_kb(order_id: str, user_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📱 Выдать номер", callback_data=AdminOrderCB(action="number", order_id=order_id, user_id=user_id).pack())],
        [InlineKeyboardButton(text="💬 Выдать код SMS", callback_data=AdminOrderCB(action="sms", order_id=order_id, user_id=user_id).pack())],
        [
            InlineKeyboardButton(text="🔐 Выдать пароль", callback_data=AdminOrderCB(action="pass", order_id=order_id, user_id=user_id).pack()),
            InlineKeyboardButton(text="❌ Нет пароля", callback_data=AdminOrderCB(action="nopass", order_id=order_id, user_id=user_id).pack())
        ],
        [InlineKeyboardButton(text="🛑 Отменить и вернуть деньги", callback_data=AdminOrderCB(action="refund", order_id=order_id, user_id=user_id).pack())]
    ])

def admin_panel_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 Пользователи", callback_data="ap_users"), InlineKeyboardButton(text="📊 Статистика", callback_data="ap_stats")],
        [InlineKeyboardButton(text="💰 Изменить баланс", callback_data="ap_balance"), InlineKeyboardButton(text="🎁 Создать промокод", callback_data="ap_promo")],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="ap_broadcast"), InlineKeyboardButton(text="🧾 История продаж", callback_data="ap_sales")],
        [InlineKeyboardButton(text="🔒 Заблокировать", callback_data="ap_ban"), InlineKeyboardButton(text="🔓 Разблокировать", callback_data="ap_unban")],
        [InlineKeyboardButton(text="🔎 Инфо о юзере", callback_data="ap_user_info"), InlineKeyboardButton(text="➕ Добавить страну", callback_data="ap_add_country")],
        [InlineKeyboardButton(text="🔙 Закрыть панель", callback_data="ap_close")]
    ])

class AntiFloodMiddleware(BaseMiddleware):
    def __init__(self, limit: float = 1.0):
        self.limit = limit
        self.users = {}
    async def __call__(self, handler, event: TelegramObject, data: Dict[str, Any]):
        user = data.get("event_from_user")
        if not user:
            return await handler(event, data)
        user_id = user.id
        now = time.time()
        if user_id in self.users and now - self.users[user_id] < self.limit:
            if isinstance(event, Message):
                await event.answer("⚠️ Не спамьте. Подождите немного.")
            elif isinstance(event, CallbackQuery):
                await event.answer("⚠️ Не спамьте.", show_alert=True)
            return
        self.users[user_id] = now
        return await handler(event, data)

class BannedUserMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: Dict[str, Any]):
        user = data.get("event_from_user")
        if user:
            user_data = await db.get_user(user.id)
            if user_data and user_data.get("is_banned"):
                if isinstance(event, Message):
                    await event.answer("🚫 Ваш аккаунт заблокирован.")
                elif isinstance(event, CallbackQuery):
                    await event.answer("🚫 Ваш аккаунт заблокирован.", show_alert=True)
                return
        return await handler(event, data)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher(storage=MemoryStorage())
dp.message.middleware(AntiFloodMiddleware(0.8))
dp.callback_query.middleware(AntiFloodMiddleware(0.8))
dp.message.middleware(BannedUserMiddleware())
dp.callback_query.middleware(BannedUserMiddleware())
router = Router()
dp.include_router(router)

async def process_referral_bonus(user_id: int, deposit_amount: float):
    user = await db.get_user(user_id)
    if user and user.get("referrer_id"):
        ref_id = str(user["referrer_id"])
        if ref_id in db.data["users"]:
            bonus = deposit_amount * 0.10
            db.data["users"][ref_id]["balance"] += bonus
            await db.save("users")
            await db.log_action(ref_id, f"Ref bonus (+{bonus} RUB) from {user_id}")
            try:
                await bot.send_message(int(ref_id), f"🎁 Ваш реферал пополнил баланс!\nВам начислено 10%: <b>{bonus} ₽</b>")
            except:
                pass

@router.message(CommandStart())
async def cmd_start(message: Message, command: Command):
    referrer_id = None
    if command.args and command.args.isdigit():
        referrer_id = int(command.args)
    await db.add_user(message.from_user.id, message.from_user.username, referrer_id)
    await db.log_action(message.from_user.id, "Started bot")
    text = (
        f"👋 Добро пожаловать в <b>Samurai Shop</b>, <b>{message.from_user.first_name}</b>!\n\n"
        f"🤖 Это лучший сервис покупки виртуальных номеров Telegram.\n"
        f"Выберите нужное действие в меню ниже 👇"
    )
    await message.answer(text, reply_markup=main_menu_kb())

@router.callback_query(F.data == "cancel_action")
async def process_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ Действие отменено.")
    await callback.answer()

@router.message(F.text == "👤 Профиль")
async def show_profile(message: Message):
    user = await db.get_user(message.from_user.id)
    if not user:
        return await message.answer("Ошибка. Напишите /start")
    bot_me = await bot.get_me()
    ref_link = f"https://t.me/{bot_me.username}?start={message.from_user.id}"
    text = (
        f"👤 <b>Ваш профиль в Samurai Shop:</b>\n\n"
        f"🆔 ID: <code>{user['user_id']}</code>\n"
        f"👤 Username: @{user['username']}\n"
        f"💰 Баланс: <b>{user['balance']:.2f} ₽</b>\n\n"
        f"🛒 Покупок: {user['purchases_count']}\n"
        f"💸 Потрачено всего: {user['total_spent']:.2f} ₽\n"
        f"📅 Регистрация: {user['register_date']}\n\n"
        f"🔗 <b>Ваша реферальная ссылка:</b>\n<code>{ref_link}</code>\n"
        f"<i>(Получайте 10% от каждого пополнения ваших рефералов!)</i>"
    )
    await message.answer(text, reply_markup=profile_kb())

@router.message(F.text == "ℹ️ Информация")
async def show_info(message: Message):
    text = (
        "ℹ️ <b>Информация о Samurai Shop</b>\n\n"
        "Мы предоставляем качественные виртуальные номера для Telegram.\n\n"
        "<b>Правила:</b>\n"
        "1. Номер выдается в одни руки.\n"
        "2. Время на получение SMS - 15 минут. Если код не пришел, деньги возвращаются.\n"
        "3. Возврат средств после успешного входа не предусмотрен.\n\n"
        "<b>Контакты:</b>\n"
        "В случае проблем используйте кнопку «📞 Поддержка»."
    )
    await message.answer(text)

@router.callback_query(F.data == "top_users")
async def show_top_users(callback: CallbackQuery):
    users = list(db.data["users"].values())
    users.sort(key=lambda x: x["purchases_count"], reverse=True)
    text = "🏆 <b>Топ пользователей по покупкам:</b>\n\n"
    for i, u in enumerate(users[:10], 1):
        uname = f"@{u['username']}" if u['username'] != "Unknown" else f"ID: {u['user_id']}"
        text += f"{i}. {uname} — {u['purchases_count']} шт.\n"
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_profile")]]))

@router.callback_query(F.data == "history")
async def show_history(callback: CallbackQuery):
    user_sales = [s for s in db.data["sales"] if s["user_id"] == callback.from_user.id]
    if not user_sales:
        text = "🤷‍♂️ У вас пока нет покупок."
    else:
        text = "📜 <b>Последние 5 покупок:</b>\n\n"
        for s in user_sales[-5:]:
            status_emoji = "✅" if s["status"] == "completed" else "⏳" if s["status"] == "pending" else "❌"
            text += f"ID: <code>{s['order_id']}</code> | {s['country']} | {s['price']}₽ | {status_emoji}\n"
            if s['number']:
                text += f"📞 Номер: <code>{s['number']}</code>\n"
            text += f"📅 {s['date']}\n\n"
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_profile")]]))

@router.callback_query(F.data == "back_to_profile")
async def back_to_profile(callback: CallbackQuery):
    await callback.message.delete()
    await show_profile(callback.message)

@router.message(F.text == "🎁 Промокод")
@router.callback_query(F.data == "enter_promo")
async def ask_promo(event: Message | CallbackQuery, state: FSMContext):
    msg = event.message if isinstance(event, CallbackQuery) else event
    await msg.answer("🎁 Введите промокод Samurai Shop:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_promo)
    if isinstance(event, CallbackQuery):
        await event.answer()

@router.message(States.waiting_for_promo)
async def process_promo(message: Message, state: FSMContext):
    promo_code = message.text.strip()
    user_id_str = str(message.from_user.id)
    if promo_code not in db.data["promo"]:
        return await message.answer("❌ Промокод не найден.", reply_markup=cancel_inline_kb())
    promo = db.data["promo"][promo_code]
    user = db.data["users"][user_id_str]
    if promo_code in user["used_promocodes"]:
        return await message.answer("❌ Вы уже использовали этот промокод.")
    if len(promo["used_by"]) >= promo["max_uses"]:
        return await message.answer("❌ Этот промокод больше не действителен (лимит активаций).")
    reward = promo["amount"]
    user["balance"] += reward
    user["used_promocodes"].append(promo_code)
    promo["used_by"].append(user_id_str)
    await db.save("users")
    await db.save("promo")
    await db.log_action(message.from_user.id, f"Used promo {promo_code} (+{reward})")
    await message.answer(f"✅ Промокод успешно активирован!\nНа ваш баланс зачислено <b>{reward} ₽</b>.")
    await state.clear()

@router.message(F.text == "💳 Пополнить баланс")
async def deposit_menu(message: Message):
    await message.answer("💳 Выберите метод пополнения баланса:", reply_markup=payment_methods_kb())

@router.callback_query(PaymentCB.filter())
async def process_payment_method(callback: CallbackQuery, callback_data: PaymentCB, state: FSMContext):
    if callback_data.method == "stars":
        await callback.message.edit_text("⭐ Выберите сумму пополнения (Удерживается комиссия 20%):", reply_markup=stars_amounts_kb())
    else:
        await state.update_data(payment_method=callback_data.method)
        await callback.message.edit_text("💰 Введите сумму пополнения в <b>рублях</b> (от 50 до 10000):", reply_markup=cancel_inline_kb())
        await state.set_state(States.waiting_for_deposit_amount)
    await callback.answer()

@router.callback_query(F.data.startswith("stars_"))
async def process_stars_invoice(callback: CallbackQuery):
    amount = int(callback.data.split("_")[1])
    stars_amount = int(amount * STARS_RATE)
    prices = [LabeledPrice(label=f"Пополнение на {amount}₽", amount=stars_amount)]
    await bot.send_invoice(
        chat_id=callback.message.chat.id,
        title="Пополнение баланса",
        description=f"Пополнение баланса Samurai Shop на {amount}₽ (зачислится {amount * 0.8}₽)",
        payload=f"dep_{callback.from_user.id}_{amount}",
        provider_token="",
        currency="XTR",
        prices=prices
    )
    await callback.answer()

@router.message(States.waiting_for_deposit_amount)
async def generate_invoice(message: Message, state: FSMContext):
    try:
        amount = float(message.text.replace(",", "."))
        if not (50 <= amount <= 10000):
            raise ValueError
    except ValueError:
        return await message.answer("❌ Пожалуйста, введите корректное число от 50 до 10000.")
    data = await state.get_data()
    method = data.get("payment_method")
    await state.clear()
    if method == "crypto":
        usd_amount = round(amount * RUB_TO_USD_RATE, 2)
        msg = await message.answer("⏳ Создаю счет в CryptoBot...")
        invoice = await cryptobot.create_invoice(usd_amount)
        if invoice:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="💳 Оплатить", url=invoice['bot_invoice_url'])],
                [InlineKeyboardButton(text="🔄 Проверить оплату", callback_data=CheckCryptoCB(invoice_id=invoice['invoice_id'], amount_rub=amount).pack())]
            ])
            await msg.edit_text(f"🧾 <b>Счет сформирован</b>\n\nСумма: <b>{amount} ₽</b> (~{usd_amount} USDT)\nМетод: CryptoBot\n\nОплатите счет по кнопке ниже и нажмите «Проверить оплату».", reply_markup=kb)
        else:
            await msg.edit_text("❌ Ошибка при создании счета. Попробуйте позже.")

@router.callback_query(CheckCryptoCB.filter())
async def check_crypto_payment(callback: CallbackQuery, callback_data: CheckCryptoCB):
    invoice = await cryptobot.get_invoices(callback_data.invoice_id)
    if invoice and invoice.get("status") == "paid":
        log_check = any(f"Crypto_dep_{callback_data.invoice_id}" in str(l) for l in db.data["logs"])
        if log_check:
            return await callback.answer("❌ Этот счет уже был зачислен.", show_alert=True)
        await db.update_balance(callback.from_user.id, callback_data.amount_rub)
        await db.log_action(callback.from_user.id, f"Crypto_dep_{callback_data.invoice_id} (+{callback_data.amount_rub} RUB)")
        await callback.message.edit_text(f"✅ <b>Оплата успешно получена!</b>\nВаш баланс пополнен на {callback_data.amount_rub} ₽.")
        await process_referral_bonus(callback.from_user.id, callback_data.amount_rub)
    else:
        await callback.answer("⏳ Оплата еще не найдена. Попробуйте чуть позже.", show_alert=True)

@router.pre_checkout_query()
async def pre_checkout_handler(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@router.message(F.successful_payment)
async def successful_payment_handler(message: Message):
    payload = message.successful_payment.invoice_payload
    if payload.startswith("dep_"):
        _, user_id_str, amount_str = payload.split("_")
        amount = float(amount_str)
        net_amount = amount * 0.8
        await db.update_balance(int(user_id_str), net_amount)
        await db.log_action(user_id_str, f"Stars_dep (+{net_amount} RUB)")
        await message.answer(f"✅ <b>Оплата успешно получена!</b>\nВаш баланс пополнен на {net_amount} ₽ (с учетом комиссии).")
        await process_referral_bonus(int(user_id_str), net_amount)

@router.message(F.text == "🛒 Купить номер")
async def show_catalog(message: Message):
    await message.answer("🛒 <b>Доступные страны:</b>\nВыберите страну из списка:", reply_markup=get_catalog_kb())

@router.callback_query(CatalogCB.filter(F.action == "page"))
async def catalog_page(callback: CallbackQuery, callback_data: CatalogCB):
    await callback.message.edit_reply_markup(reply_markup=get_catalog_kb(page=callback_data.page, sort=callback_data.sort))

@router.callback_query(CatalogCB.filter(F.action == "sort"))
async def catalog_sort(callback: CallbackQuery, callback_data: CatalogCB):
    await callback.message.edit_reply_markup(reply_markup=get_catalog_kb(page=callback_data.page, sort=callback_data.sort))

@router.callback_query(CatalogCB.filter(F.action == "select"))
async def catalog_select(callback: CallbackQuery, callback_data: CatalogCB):
    country = next((c for c in COUNTRIES if c["id"] == callback_data.country_id), None)
    if not country:
        return await callback.answer("❌ Ошибка: Страна не найдена.", show_alert=True)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить покупку", callback_data=BuyCB(country_id=country['id']).pack())],
        [InlineKeyboardButton(text="🔙 Назад в каталог", callback_data=CatalogCB(action="page", page=callback_data.page, sort=callback_data.sort).pack())]
    ])
    text = (
        f"🛒 <b>Подтверждение покупки</b>\n\n"
        f"🌍 Страна: {country['name']}\n"
        f"💰 Цена: <b>{country['price']} ₽</b>\n\n"
        f"Вы уверены, что хотите приобрести номер?"
    )
    await callback.message.edit_text(text, reply_markup=kb)

@router.callback_query(BuyCB.filter())
async def process_buy(callback: CallbackQuery, callback_data: BuyCB):
    user_id = callback.from_user.id
    user = await db.get_user(user_id)
    country = next((c for c in COUNTRIES if c["id"] == callback_data.country_id), None)
    if not country:
        return await callback.answer("Ошибка данных.", show_alert=True)
    price = country["price"]
    if user["balance"] < price:
        return await callback.answer("❌ Недостаточно средств на балансе!", show_alert=True)
    await db.update_balance(user_id, -price)
    order_id = f"ORD-{int(time.time())}-{user_id}"
    await db.add_sale(order_id, user_id, country["name"], price)
    await db.log_action(user_id, f"Buy {country['name']} for {price}")
    await callback.message.edit_text("🔎 Ищем подходящий номер...\nПожалуйста подождите. Админ скоро обработает ваш заказ.")
    admin_text = (
        f"📦 <b>Новая покупка в Samurai Shop!</b>\n\n"
        f"Заказ: <code>{order_id}</code>\n"
        f"Пользователь: @{user['username']} (<code>{user_id}</code>)\n"
        f"Страна: {country['name']}\n"
        f"Цена: {price} ₽\n\n"
        f"Выберите действие:"
    )
    try:
        await bot.send_message(ADMIN_ID, admin_text, reply_markup=admin_order_kb(order_id, user_id))
    except Exception as e:
        logger.error(f"Failed to send order to admin: {e}")

@router.callback_query(AdminOrderCB.filter(F.action == "number"))
async def admin_ask_number(callback: CallbackQuery, callback_data: AdminOrderCB, state: FSMContext):
    await state.update_data(order_id=callback_data.order_id, target_user=callback_data.user_id)
    await callback.message.reply(f"📱 Введите номер телефона для заказа {callback_data.order_id}:", reply_markup=cancel_inline_kb())
    await state.set_state(States.admin_giving_number)
    await callback.answer()

@router.message(States.admin_giving_number)
async def admin_save_number(message: Message, state: FSMContext):
    data = await state.get_data()
    order_id = data["order_id"]
    user_id = data["target_user"]
    number = message.text.strip()
    sale = db.get_sale(order_id)
    if sale:
        sale["number"] = number
        await db.save("sales")
        try:
            await bot.send_message(user_id, f"✅ <b>Ваш номер выдан!</b>\n\nНомер: <code>{number}</code>\n\n<i>Ожидайте SMS кода...</i>")
        except:
            pass
        await message.answer(f"✅ Номер {number} отправлен пользователю.")
    await state.clear()

@router.callback_query(AdminOrderCB.filter(F.action == "sms"))
async def admin_ask_sms(callback: CallbackQuery, callback_data: AdminOrderCB, state: FSMContext):
    await state.update_data(order_id=callback_data.order_id, target_user=callback_data.user_id)
    await callback.message.reply(f"💬 Введите SMS код для заказа {callback_data.order_id}:", reply_markup=cancel_inline_kb())
    await state.set_state(States.admin_giving_sms)
    await callback.answer()

@router.message(States.admin_giving_sms)
async def admin_save_sms(message: Message, state: FSMContext):
    data = await state.get_data()
    order_id = data["order_id"]
    user_id = data["target_user"]
    sms = message.text.strip()
    sale = db.get_sale(order_id)
    if sale:
        sale["sms_code"] = sms
        sale["status"] = "completed"
        await db.save("sales")
        try:
            await bot.send_message(user_id, f"💬 <b>Пришел SMS код!</b>\n\nКод: <code>{sms}</code>\nЗаказ: {order_id}")
        except:
            pass
        await message.answer(f"✅ Код {sms} отправлен.")
    await state.clear()

@router.callback_query(AdminOrderCB.filter(F.action == "pass"))
async def admin_ask_pass(callback: CallbackQuery, callback_data: AdminOrderCB, state: FSMContext):
    await state.update_data(order_id=callback_data.order_id, target_user=callback_data.user_id)
    await callback.message.reply(f"🔐 Введите облачный пароль (2FA) для {callback_data.order_id}:", reply_markup=cancel_inline_kb())
    await state.set_state(States.admin_giving_password)
    await callback.answer()

@router.message(States.admin_giving_password)
async def admin_save_pass(message: Message, state: FSMContext):
    data = await state.get_data()
    order_id = data["order_id"]
    user_id = data["target_user"]
    pwd = message.text.strip()
    sale = db.get_sale(order_id)
    if sale:
        sale["password"] = pwd
        await db.save("sales")
        try:
            await bot.send_message(user_id, f"🔐 <b>Для входа требуется 2FA пароль:</b>\n\nПароль: <code>{pwd}</code>")
        except:
            pass
        await message.answer(f"✅ Пароль отправлен.")
    await state.clear()

@router.callback_query(AdminOrderCB.filter(F.action == "nopass"))
async def admin_no_pass(callback: CallbackQuery, callback_data: AdminOrderCB):
    try:
        await bot.send_message(callback_data.user_id, f"ℹ️ <b>Информация по заказу {callback_data.order_id}</b>\nНа аккаунте нет облачного пароля (2FA). Вы можете безопасно войти.")
        await callback.answer("Сообщение отправлено.")
    except:
        await callback.answer("Ошибка отправки.", show_alert=True)

@router.callback_query(AdminOrderCB.filter(F.action == "refund"))
async def admin_refund(callback: CallbackQuery, callback_data: AdminOrderCB):
    sale = db.get_sale(callback_data.order_id)
    if sale and sale["status"] != "refunded":
        sale["status"] = "refunded"
        await db.update_balance(callback_data.user_id, sale["price"])
        user_id_str = str(callback_data.user_id)
        db.data["users"][user_id_str]["purchases_count"] -= 1
        db.data["users"][user_id_str]["total_spent"] -= sale["price"]
        await db.save("sales")
        await db.save("users")
        try:
            await bot.send_message(callback_data.user_id, f"🛑 <b>Заказ {callback_data.order_id} отменен!</b>\nСредства ({sale['price']} ₽) возвращены на баланс.")
        except:
            pass
        await callback.message.edit_text(callback.message.html_text + "\n\n<b>[ОТМЕНЕН И ВОЗВРАЩЕН]</b>")
    else:
        await callback.answer("Уже отменен или не найден.", show_alert=True)

@router.message(F.text == "📞 Поддержка")
async def support_menu(message: Message, state: FSMContext):
    await message.answer("📞 Опишите вашу проблему или задайте вопрос одним сообщением:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_support_msg)

@router.message(States.waiting_for_support_msg)
async def support_receive(message: Message, state: FSMContext):
    ticket_id = f"T-{int(time.time())}"
    ticket = {
        "id": ticket_id,
        "user_id": message.from_user.id,
        "username": message.from_user.username,
        "text": message.text,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "open"
    }
    db.data["tickets"].append(ticket)
    await db.save("tickets")
    await message.answer("✅ Ваше обращение отправлено. Ожидайте ответа администратора.")
    await state.clear()
    admin_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Ответить", callback_data=SupportCB(action="reply", ticket_id=ticket_id, user_id=message.from_user.id).pack())],
        [InlineKeyboardButton(text="🔒 Закрыть тикет", callback_data=SupportCB(action="close", ticket_id=ticket_id, user_id=message.from_user.id).pack())]
    ])
    admin_text = f"🆘 <b>Новое обращение!</b>\nТикет: {ticket_id}\nОт: @{message.from_user.username} (<code>{message.from_user.id}</code>)\n\n<b>Текст:</b>\n{message.text}"
    try:
        await bot.send_message(ADMIN_ID, admin_text, reply_markup=admin_kb)
    except Exception as e:
        logger.error(f"Failed sending ticket: {e}")

@router.callback_query(SupportCB.filter(F.action == "reply"))
async def support_reply_start(callback: CallbackQuery, callback_data: SupportCB, state: FSMContext):
    await state.update_data(target_user=callback_data.user_id, ticket_id=callback_data.ticket_id)
    await callback.message.reply(f"Напишите ответ для тикета {callback_data.ticket_id}:", reply_markup=cancel_inline_kb())
    await state.set_state(States.admin_replying_support)
    await callback.answer()

@router.message(States.admin_replying_support)
async def support_reply_send(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = data["target_user"]
    ticket_id = data["ticket_id"]
    try:
        await bot.send_message(user_id, f"👨‍💻 <b>Ответ поддержки (Тикет {ticket_id}):</b>\n\n{message.text}")
        await message.answer("✅ Ответ отправлен пользователю.")
        for t in db.data["tickets"]:
            if t["id"] == ticket_id:
                t["status"] = "closed"
        await db.save("tickets")
    except:
        await message.answer("❌ Не удалось отправить ответ (пользователь заблокировал бота).")
    await state.clear()

@router.callback_query(SupportCB.filter(F.action == "close"))
async def support_close(callback: CallbackQuery, callback_data: SupportCB):
    for t in db.data["tickets"]:
        if t["id"] == callback_data.ticket_id:
            t["status"] = "closed"
    await db.save("tickets")
    await callback.message.edit_text(callback.message.html_text + "\n\n<b>[ЗАКРЫТ]</b>")

@router.message(F.text == "admin11")
async def admin_auth(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("🔐 Введите пароль администратора:")
    await state.set_state(States.waiting_for_admin_pass)

@router.message(States.waiting_for_admin_pass)
async def admin_auth_check(message: Message, state: FSMContext):
    if message.text == "7777":
        await message.answer("✅ Доступ разрешен. Добро пожаловать в админ-панель.", reply_markup=admin_panel_kb())
    else:
        await message.answer("❌ Неверный пароль.")
    await state.clear()

@router.callback_query(F.data == "ap_close")
async def ap_close(callback: CallbackQuery):
    await callback.message.delete()

@router.callback_query(F.data == "ap_stats")
async def ap_stats(callback: CallbackQuery):
    users_count = len(db.data["users"])
    total_balance = sum(u["balance"] for u in db.data["users"].values())
    completed_sales = [s for s in db.data["sales"] if s["status"] == "completed"]
    sales_count = len(completed_sales)
    total_income = sum(s["price"] for s in completed_sales)
    text = (
        f"📊 <b>Статистика проекта Samurai Shop</b>\n\n"
        f"👥 Пользователей: {users_count}\n"
        f"💰 Общий баланс юзеров: {total_balance:.2f} ₽\n\n"
        f"🛒 Успешных продаж: {sales_count}\n"
        f"💵 Общий доход: {total_income:.2f} ₽"
    )
    await callback.message.edit_text(text, reply_markup=admin_panel_kb())

@router.callback_query(F.data == "ap_broadcast")
async def ap_broadcast_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("📢 Отправьте сообщение для рассылки всем пользователям:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_broadcast)

@router.message(States.waiting_for_broadcast)
async def ap_broadcast_send(message: Message, state: FSMContext):
    users = db.data["users"].keys()
    sent, failed = 0, 0
    msg = await message.answer(f"⏳ Начинаю рассылку ({len(users)} пользователей)...")
    for uid in users:
        try:
            await message.copy_to(chat_id=int(uid))
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await msg.edit_text(f"✅ Рассылка завершена!\nУспешно: {sent}\nОшибок: {failed}")
    await state.clear()

@router.callback_query(F.data == "ap_balance")
async def ap_balance_user(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("💰 Введите ID пользователя:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_balance_user)

@router.message(States.waiting_for_balance_user)
async def ap_balance_amount(message: Message, state: FSMContext):
    if message.text not in db.data["users"]:
        return await message.answer("❌ Пользователь не найден. Введите ID снова:")
    await state.update_data(target_user=message.text)
    await message.answer("💰 Введите сумму (можно с минусом для списания):", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_balance_amount)

@router.message(States.waiting_for_balance_amount)
async def ap_balance_finish(message: Message, state: FSMContext):
    try:
        amount = float(message.text)
        data = await state.get_data()
        uid = data["target_user"]
        db.data["users"][uid]["balance"] += amount
        await db.save("users")
        await message.answer(f"✅ Баланс пользователя {uid} изменен на {amount} ₽.\nТекущий баланс: {db.data['users'][uid]['balance']:.2f} ₽")
        try:
            await bot.send_message(int(uid), f"💰 Ваш баланс был изменен администратором на {amount} ₽.")
        except: pass
    except ValueError:
        await message.answer("❌ Ошибка формата суммы.")
    await state.clear()

@router.callback_query(F.data == "ap_promo")
async def ap_promo_name(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("🎁 Введите название промокода (например: FREE50):", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_promo_name)

@router.message(States.waiting_for_promo_name)
async def ap_promo_amount(message: Message, state: FSMContext):
    await state.update_data(promo_name=message.text.strip())
    await message.answer("💰 Введите сумму награды (в рублях):", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_promo_amount)

@router.message(States.waiting_for_promo_amount)
async def ap_promo_uses(message: Message, state: FSMContext):
    try:
        amount = float(message.text)
        await state.update_data(promo_amount=amount)
        await message.answer("🔢 Введите количество активаций (целое число):", reply_markup=cancel_inline_kb())
        await state.set_state(States.waiting_for_promo_uses)
    except:
        await message.answer("❌ Неверная сумма.")

@router.message(States.waiting_for_promo_uses)
async def ap_promo_finish(message: Message, state: FSMContext):
    try:
        uses = int(message.text)
        data = await state.get_data()
        name = data["promo_name"]
        db.data["promo"][name] = {
            "amount": data["promo_amount"],
            "max_uses": uses,
            "used_by": []
        }
        await db.save("promo")
        await message.answer(f"✅ Промокод <code>{name}</code> на {data['promo_amount']} ₽ ({uses} активаций) успешно создан!")
    except:
        await message.answer("❌ Неверное число.")
    await state.clear()

@router.callback_query(F.data == "ap_ban")
async def ap_ban_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("🔒 Введите ID пользователя для блокировки:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_ban_user)

@router.message(States.waiting_for_ban_user)
async def ap_ban_finish(message: Message, state: FSMContext):
    uid = message.text.strip()
    if uid in db.data["users"]:
        db.data["users"][uid]["is_banned"] = True
        await db.save("users")
        await message.answer(f"✅ Пользователь {uid} заблокирован.")
    else:
        await message.answer("❌ Пользователь не найден.")
    await state.clear()

@router.callback_query(F.data == "ap_unban")
async def ap_unban_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("🔓 Введите ID пользователя для разблокировки:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_unban_user)

@router.message(States.waiting_for_unban_user)
async def ap_unban_finish(message: Message, state: FSMContext):
    uid = message.text.strip()
    if uid in db.data["users"]:
        db.data["users"][uid]["is_banned"] = False
        await db.save("users")
        await message.answer(f"✅ Пользователь {uid} разблокирован.")
    else:
        await message.answer("❌ Пользователь не найден.")
    await state.clear()

@router.callback_query(F.data == "ap_sales")
async def ap_sales(callback: CallbackQuery):
    sales = db.data["sales"][-10:]
    if not sales:
        return await callback.answer("🤷‍♂️ Продаж пока нет.", show_alert=True)
    text = "🧾 <b>Последние 10 транзакций:</b>\n\n"
    for s in reversed(sales):
        text += f"ID: <code>{s['order_id']}</code> | UID: {s['user_id']}\nТовар: {s['country']} - {s['price']}₽ | {s['status']}\n\n"
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="ap_stats")]]))

@router.callback_query(F.data == "ap_users")
async def ap_users(callback: CallbackQuery):
    await callback.answer("Всего пользователей: " + str(len(db.data["users"])), show_alert=True)

@router.callback_query(F.data == "ap_user_info")
async def ap_user_info_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("🔎 Введите ID пользователя:", reply_markup=cancel_inline_kb())
    await state.set_state(States.waiting_for_user_info)

@router.message(States.waiting_for_user_info)
async def ap_user_info_finish(message: Message, state: FSMContext):
    uid = message.text.strip()
    user = await db.get_user(int(uid)) if uid.isdigit() else None
    if not user:
        return await message.answer("❌ Пользователь не найден.")
    text = (
        f"👤 <b>Детали пользователя:</b>\n"
        f"ID: {user['user_id']}\n"
        f"Username: @{user['username']}\n"
        f"Баланс: {user['balance']} ₽\n"
        f"Потрачено: {user['total_spent']} ₽\n"
        f"Кол-во покупок: {user['purchases_count']}\n"
        f"Дата регистрации: {user['register_date']}\n"
        f"Забанен: {'Да' if user['is_banned'] else 'Нет'}\n"
        f"Пригласитель (Referrer ID): {user['referrer_id'] or 'Нет'}\n"
        f"Активировано промокодов: {len(user['used_promocodes'])}"
    )
    await message.answer(text)
    await state.clear()

@router.callback_query(F.data == "ap_add_country")
async def ap_add_country_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("➕ Введите данные новой страны в формате:\n`id|Название|Цена`\n\nПример: `kz|🇰🇿 Казахстан|150`", reply_markup=cancel_inline_kb(), parse_mode=ParseMode.MARKDOWN)
    await state.set_state(States.waiting_for_country_data)

@router.message(States.waiting_for_country_data)
async def ap_add_country_finish(message: Message, state: FSMContext):
    try:
        cid, name, price = message.text.split("|")
        COUNTRIES.append({
            "id": cid.strip(),
            "name": name.strip(),
            "price": float(price.strip())
        })
        await message.answer(f"✅ Страна {name.strip()} успешно добавлена с ценой {price.strip()}₽!")
    except Exception:
        await message.answer("❌ Неверный формат. Нужно: id|Название|Цена")
    await state.clear()

async def main():
    logger.info("Samurai Shop Bot is starting...")
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN":
        logger.error("Please set the BOT_TOKEN variable!")
        return
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")