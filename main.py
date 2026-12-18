import logging
import os
import random
from contextlib import asynccontextmanager

import aiosqlite
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Update, WebAppInfo

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("resale_shop")

# ================= ТВОИ НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9161254237:AAHtvOl_Z1wvkiDgIomrFtzXG9Kz8VJwxmc")
ADMIN_USERNAME = "mackenzie_junior"  # Поддержка и владелец (без @)
ADMIN_ID_ENV = int(os.getenv("ADMIN_ID", "0"))

# ВСТАВЬ СЮДА ЧИСЛОВОЙ ID КАНАЛА ПРЕДЗАКАЗОВ (например -1001234567890)
ORDERS_CHANNEL_ID = int(os.getenv("ORDERS_CHANNEL_ID", "0"))

# Твои ссылки
GROUP_URL = "https://t.me/resalee_group"
GROUP_USERNAME = "@resalee_group"
SHOP_URL = "https://t.me/resale_shop_md"
SHOP_USERNAME = "@resale_shop_md"
REVIEWS_URL = "https://t.me/+vMgyFXUhjM4xMTdi"

BASE_WEBHOOK_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
DB_PATH = "clothes_shop.db"

DEFAULT_EUR_RATE = 19.96
DEFAULT_USD_RATE = 18.60

# ================= КАТАЛОГ КАТЕГОРИЙ И БРЕНДОВ =================
CATALOG_STRUCTURE: dict[str, list[str]] = {
    "Куртки": [
        "Burberry", "Arc’teryx", "The North Face", "Stone Island",
        "C.P. Company", "Moncler", "Corteiz", "Canada Goose",
        "Patagonia", "Rick Owens", "Prada", "Maison Margiela",
        "Trapstar", "Nocta"
    ],
    "Худи": [
        "Fear of God Essentials", "Sp5der", "Denim Tears", "Represent",
        "Stüssy", "Supreme", "Balenciaga", "Vetements",
        "Corteiz", "Trapstar", "Broken Planet", "Syna World",
        "Kith", "Hellstar", "Gallery Dept."
    ],
    "Штаны и джинсы": [
        "Purple Brand", "AMIRI", "Carhartt WIP", "Acne Studios",
        "Ksubi", "Chrome Hearts", "Rick Owens", "Balenciaga",
        "Corteiz", "Trapstar", "Gallery Dept.", "Dickies",
        "Levi’s", "Kapital", "Diesel"
    ],
    "Футболки": [
        "Vetements", "Balenciaga", "Off-White", "Hellstar",
        "Gallery Dept.", "Stüssy", "Supreme", "Corteiz",
        "Trapstar", "Broken Planet", "Kith", "Fear of God Essentials",
        "Palm Angels", "Rhude", "Chrome Hearts"
    ],
    "Рюкзаки": [
        "Sprayground", "Louis Vuitton", "Dior", "Prada",
        "Arc’teryx", "Salomon", "Eastpak", "The North Face",
        "Carhartt WIP", "Gucci", "Balenciaga", "Goyard",
        "MCM", "Supreme", "Chrome Hearts"
    ],
    "Очки": [
        "Prada", "Balenciaga", "Cartier", "Chrome Hearts",
        "Gucci", "Louis Vuitton", "Off-White", "Dior",
        "Tom Ford"
    ],
    "Кепки": [
        "Chrome Hearts", "Balenciaga", "Supreme", "Stüssy",
        "Corteiz", "Polo Ralph Lauren", "Burberry", "Gucci",
        "Prada", "Arc’teryx", "Carhartt WIP", "Von Dutch",
        "AMIRI"
    ],
    "Носки": [
        "Nike", "Stüssy", "Supreme", "Off-White",
        "Fear of God Essentials", "Vetements", "Balenciaga", "Chrome Hearts",
        "Carhartt WIP", "Palace", "Hidden NY", "Human Made",
        "Happy Socks", "Adidas", "Gucci"
    ],
    "Перчатки": [
        "The North Face", "Arc’teryx", "Carhartt WIP", "Stone Island",
        "Supreme", "Stüssy", "Prada", "Burberry",
        "Moncler", "Canada Goose", "Chrome Hearts"
    ],
}
CATEGORIES_LIST = list(CATALOG_STRUCTURE.keys())

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# ================= БАЗА ДАННЫХ =================
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                category TEXT NOT NULL,
                name TEXT NOT NULL,
                price_mdl REAL NOT NULL,
                sizes TEXT NOT NULL,
                photo_id TEXT NOT NULL,
                is_active INTEGER DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS preorders (
                order_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                username TEXT,
                full_name TEXT,
                product_id INTEGER,
                brand TEXT,
                category TEXT,
                product_name TEXT,
                size TEXT,
                price_text TEXT,
                contact_info TEXT,
                status TEXT DEFAULT 'new'
            )
        """)
        await db.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('eur_rate', ?)",
            (str(DEFAULT_EUR_RATE),)
        )
        await db.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('usd_rate', ?)",
            (str(DEFAULT_USD_RATE),)
        )
        if ADMIN_ID_ENV:
            await db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('admin_id', ?)",
                (str(ADMIN_ID_ENV),)
            )
        await db.commit()


async def get_setting(key: str, default: str = "") -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default


async def set_setting(key: str, value: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value)
        )
        await db.commit()


async def is_admin(user: types.User) -> bool:
    uname = (user.username or "").lower()
    if uname == ADMIN_USERNAME.lower():
        await set_setting("admin_id", str(user.id))
        return True
    saved_id = await get_setting("admin_id", "0")
    return saved_id.isdigit() and int(saved_id) == user.id and user.id != 0


async def calc_prices(price_mdl: float) -> dict:
    eur_rate = float(await get_setting("eur_rate", str(DEFAULT_EUR_RATE)))
    usd_rate = float(await get_setting("usd_rate", str(DEFAULT_USD_RATE)))
    eur = round(price_mdl / eur_rate, 1)
    usd = round(price_mdl / usd_rate, 1)
    return {
        "mdl": int(price_mdl) if price_mdl.is_integer() else round(price_mdl, 2),
        "eur": int(eur) if eur.is_integer() else eur,
        "usd": int(usd) if usd.is_integer() else usd,
    }


async def format_prices(price_mdl: float) -> str:
    p = await calc_prices(price_mdl)
    return f"<b>{p['mdl']} MDL</b> / ~{p['eur']} EUR / ~{p['usd']} USD"


async def send_order_notifications(bot_instance: Bot, photo_id: str, caption: str):
    # 1. Отправка в закрытый канал предзаказов
    if ORDERS_CHANNEL_ID != 0:
        try:
            await bot_instance.send_photo(
                chat_id=ORDERS_CHANNEL_ID,
                photo=photo_id,
                caption=caption,
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"Ошибка отправки в канал заказов ({ORDERS_CHANNEL_ID}): {e}")

    # 2. Дубль в личку админу
    admin_id_str = await get_setting("admin_id", "0")
    if admin_id_str.isdigit() and int(admin_id_str) != 0:
        try:
            await bot_instance.send_photo(
                chat_id=int(admin_id_str),
                photo=photo_id,
                caption=caption,
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"Ошибка отправки админу: {e}")


# ================= FSM СОСТОЯНИЯ =================
class AddProductState(StatesGroup):
    category = State()
    brand = State()
    photo = State()
    name = State()
    price_mdl = State()
    sizes = State()


class PreorderState(StatesGroup):
    waiting_contact = State()


class RateEditState(StatesGroup):
    waiting_rates = State()


# ================= КЛАВИАТУРЫ =================
def main_menu_kb(admin: bool = False) -> InlineKeyboardMarkup:
    rows = []
    if BASE_WEBHOOK_URL:
        rows.append([
            InlineKeyboardButton(
                text="🌐 Открыть сайт RESALE",
                web_app=WebAppInfo(url=f"{BASE_WEBHOOK_URL}/")
            )
        ])
    rows.append([InlineKeyboardButton(text="🛍 Каталог в боте", callback_data="catalog")])
    rows.append([
        InlineKeyboardButton(text="💬 Группа", url=GROUP_URL),
        InlineKeyboardButton(text="🏪 Магазин", url=SHOP_URL),
    ])
    rows.append([
        InlineKeyboardButton(text="⭐ Отзывы", url=REVIEWS_URL),
        InlineKeyboardButton(text="📦 Мои заказы", callback_data="my_orders"),
    ])
    rows.append([
        InlineKeyboardButton(text="🆘 Поддержка", url=f"https://t.me/{ADMIN_USERNAME}")
    ])
    if admin:
        rows.append([InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ================= КЛИЕНТСКАЯ ЧАСТЬ БОТА =================
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    admin = await is_admin(message.from_user)
    text = (
        f"👋 Привет, <b>{message.from_user.first_name or 'друг'}</b>!\n\n"
        f"Добро пожаловать в <b>RESALE</b> — магазин брендовой одежды и аксессуаров.\n"
        f"Открывай сайт или каталог в боте, выбирай вещь и оформляй предзаказ.\n\n"
        f"<i>Хочешь такой же бот? По вопросам приобретения: @stella_org</i>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_kb(admin))


@dp.callback_query(F.data == "home")
async def cb_home(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    admin = await is_admin(call.from_user)
    text = (
        f"👋 Главное меню <b>RESALE</b>.\n"
        f"Выбирай раздел ниже:\n\n"
        f"<i>Хочешь такой же бот? По вопросам приобретения: @stella_org</i>"
    )
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=main_menu_kb(admin))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=main_menu_kb(admin))


@dp.callback_query(F.data == "catalog")
async def cb_catalog(call: types.CallbackQuery):
    await call.answer()
    rows = []
    for i in range(0, len(CATEGORIES_LIST), 2):
        pair = CATEGORIES_LIST[i:i + 2]
        rows.append([
            InlineKeyboardButton(text=cat, callback_data=f"cat_idx:{i + j}")
            for j, cat in enumerate(pair)
        ])
    rows.append([InlineKeyboardButton(text="⬅️ В главное меню", callback_data="home")])
    text = "📂 <b>Выберите категорию:</b>"
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("cat_idx:"))
async def cb_category_brands(call: types.CallbackQuery):
    await call.answer()
    cat_idx = int(call.data.split(":")[1])
    category = CATEGORIES_LIST[cat_idx]
    base_brands = CATALOG_STRUCTURE[category]

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT brand FROM products WHERE category = ? AND is_active = 1",
            (category,)
        )
        db_brands = [r[0] for r in await cur.fetchall()]

    brands = list(dict.fromkeys(base_brands + db_brands))
    rows = []
    for i in range(0, len(brands), 2):
        pair = brands[i:i + 2]
        rows.append([
            InlineKeyboardButton(text=b, callback_data=f"br_idx:{cat_idx}:{i + j}")
            for j, b in enumerate(pair)
        ])
    rows.append([InlineKeyboardButton(text="⬅️ Назад к категориям", callback_data="catalog")])

    text = f"📂 Категория: <b>{category}</b>\n🏷 Выберите бренд:"
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("br_idx:"))
async def cb_brand_items(call: types.CallbackQuery):
    await call.answer()
    _, cat_idx_s, br_idx_s = call.data.split(":", 2)
    cat_idx, br_idx = int(cat_idx_s), int(br_idx_s)
    category = CATEGORIES_LIST[cat_idx]
    base_brands = CATALOG_STRUCTURE[category]

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT brand FROM products WHERE category = ? AND is_active = 1",
            (category,)
        )
        db_brands = [r[0] for r in await cur.fetchall()]

    brands = list(dict.fromkeys(base_brands + db_brands))
    brand = brands[br_idx]

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, name, price_mdl FROM products WHERE category = ? AND brand = ? AND is_active = 1 ORDER BY id DESC",
            (category, brand)
        )
        items = await cur.fetchall()

    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"⬅️ Назад ({category})", callback_data=f"cat_idx:{cat_idx}")]
        ])
        text = f"📂 <b>{category}</b> → 🏷 <b>{brand}</b>\n\nПока в этом разделе нет загруженных позиций."
        if call.message.photo:
            await call.message.delete()
            await call.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
        return

    rows = []
    for item in items:
        mdl_val = int(item["price_mdl"]) if float(item["price_mdl"]).is_integer() else item["price_mdl"]
        rows.append([
            InlineKeyboardButton(
                text=f"{item['name']} — {mdl_val} MDL",
                callback_data=f"item:{item['id']}:{cat_idx}:{br_idx}"
            )
        ])
    rows.append([InlineKeyboardButton(text=f"⬅️ Назад ({category})", callback_data=f"cat_idx:{cat_idx}")])

    text = f"📂 <b>{category}</b> → 🏷 <b>{brand}</b>\nНажмите на модель:"
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("item:"))
async def cb_show_item(call: types.CallbackQuery):
    await call.answer()
    parts = call.data.split(":")
    prod_id = int(parts[1])
    cat_idx = int(parts[2]) if len(parts) > 2 else 0
    br_idx = int(parts[3]) if len(parts) > 3 else 0

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (prod_id,))
        item = await cur.fetchone()

    if not item:
        return await call.message.answer("Товар не найден.")

    price_line = await format_prices(float(item["price_mdl"]))
    sizes_list = [s.strip() for s in item["sizes"].split(",") if s.strip()]

    rows = []
    for i in range(0, len(sizes_list), 3):
        chunk = sizes_list[i:i + 3]
        rows.append([
            InlineKeyboardButton(text=f"🛒 Размер {sz}", callback_data=f"preorder:{prod_id}:{sz}")
            for sz in chunk
        ])
    rows.append([InlineKeyboardButton(text="⬅️ Назад к списку", callback_data=f"br_idx:{cat_idx}:{br_idx}")])

    caption = (
        f"📂 {item['category']} | 🏷 <b>{item['brand']}</b>\n"
        f"👕 <b>{item['name']}</b>\n\n"
        f"💰 Цена: {price_line}\n"
        f"📏 Размеры: <code>{item['sizes']}</code>\n\n"
        f"👇 <i>Нажмите на размер для предзаказа:</i>"
    )
    await call.message.delete()
    await call.message.answer_photo(
        photo=item["photo_id"],
        caption=caption,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@dp.callback_query(F.data.startswith("preorder:"))
async def cb_start_preorder(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    _, prod_id_str, size = call.data.split(":", 2)
    await state.update_data(prod_id=int(prod_id_str), size=size)
    await state.set_state(PreorderState.waiting_contact)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Использовать мой Telegram (@ник)", callback_data="use_tg_contact")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="home")]
    ])
    await call.message.answer(
        f"📝 <b>Оформление предзаказа</b> (размер: <b>{size}</b>)\n\n"
        f"Напишите телефон, Instagram или комментарий, либо нажмите кнопку ниже:",
        parse_mode="HTML",
        reply_markup=kb
    )


async def finalize_preorder(user: types.User, bot_instance: Bot, state: FSMContext, contact_info: str, reply_target: types.Message):
    data = await state.get_data()
    prod_id = data.get("prod_id")
    size = data.get("size", "Не указан")
    await state.clear()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM products WHERE id = ?", (prod_id,))
        item = await cur.fetchone()
        if not item:
            return await reply_target.answer("Ошибка: товар не найден.")

        price_text = await format_prices(float(item["price_mdl"]))
        order_id = random.randint(10000, 99999)

        await db.execute("""
            INSERT INTO preorders (order_id, user_id, username, full_name, product_id, brand, category, product_name, size, price_text, contact_info)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id, user.id, user.username or "", user.full_name or "Покупатель",
            prod_id, item["brand"], item["category"], item["name"], size, price_text, contact_info
        ))
        await db.commit()

    await reply_target.answer(
        f"✅ <b>Предзаказ №{order_id} принят!</b>\n\n"
        f"👕 Вещь: <b>{item['brand']} — {item['name']}</b>\n"
        f"📏 Размер: <b>{size}</b>\n"
        f"💰 Цена: {price_text}\n"
        f"📞 Связь: <code>{contact_info}</code>\n\n"
        f"Поддержка скоро свяжется с вами!",
        parse_mode="HTML",
        reply_markup=main_menu_kb(await is_admin(user))
    )

    user_link = f"@{user.username}" if user.username else f"<a href='tg://user?id={user.id}'>{user.full_name}</a>"
    admin_caption = (
        f"🔥 <b>НОВЫЙ ПРЕДЗАКАЗ №{order_id}</b> (из бота)\n\n"
        f"📂 Категория: <b>{item['category']}</b>\n"
        f"🏷 Бренд: <b>{item['brand']}</b>\n"
        f"👕 Товар: <b>{item['name']}</b>\n"
        f"📏 Размер: <b>{size}</b>\n"
        f"💰 Цена: {price_text}\n\n"
        f"👤 Клиент: {user_link} (ID: <code>{user.id}</code>)\n"
        f"📞 Контакт: <code>{contact_info}</code>"
    )
    await send_order_notifications(bot_instance, item["photo_id"], admin_caption)


@dp.callback_query(PreorderState.waiting_contact, F.data == "use_tg_contact")
async def cb_use_tg_contact(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    contact = f"@{call.from_user.username}" if call.from_user.username else f"Telegram ID: {call.from_user.id}"
    await finalize_preorder(call.from_user, call.bot, state, contact, call.message)


@dp.message(PreorderState.waiting_contact)
async def msg_preorder_contact(message: types.Message, state: FSMContext):
    await finalize_preorder(message.from_user, message.bot, state, (message.text or "Без комментария").strip(), message)


@dp.callback_query(F.data == "my_orders")
async def cb_my_orders(call: types.CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM preorders WHERE user_id = ? ORDER BY order_id DESC LIMIT 5",
            (call.from_user.id,)
        )
        orders = await cur.fetchall()

    if not orders:
        return await call.answer("У вас пока нет предзаказов", show_alert=True)

    await call.answer()
    lines = ["📦 <b>Ваши последние предзаказы:</b>\n"]
    for o in orders:
        lines.append(f"• <b>№{o['order_id']}</b>: {o['brand']} {o['product_name']} (р-р {o['size']})")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ В главное меню", callback_data="home")]])
    await call.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


# ================= АДМИН-ПАНЕЛЬ (/admin) =================
@dp.message(Command("admin"))
async def cmd_admin(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.clear()
    await show_admin_menu(message)


@dp.callback_query(F.data == "admin_panel")
async def cb_admin_panel(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    if not await is_admin(call.from_user):
        return
    await state.clear()
    await show_admin_menu(call.message, edit=True)


async def show_admin_menu(msg: types.Message, edit: bool = False):
    eur = await get_setting("eur_rate", str(DEFAULT_EUR_RATE))
    usd = await get_setting("usd_rate", str(DEFAULT_USD_RATE))
    async with aiosqlite.connect(DB_PATH) as db:
        total_items = (await (await db.execute("SELECT COUNT(*) FROM products WHERE is_active = 1")).fetchone())[0]
        total_orders = (await (await db.execute("SELECT COUNT(*) FROM preorders")).fetchone())[0]

    text = (
        f"⚙️ <b>Админ-панель RESALE</b>\n\n"
        f"👕 Товаров на сайте и в боте: <b>{total_items}</b>\n"
        f"📦 Всего предзаказов: <b>{total_orders}</b>\n"
        f"💱 Курсы: 1 EUR = <b>{eur} MDL</b> | 1 USD = <b>{usd} MDL</b>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить вещь в каталог", callback_data="adm:add_item")],
        [InlineKeyboardButton(text="🗑 Удалить вещь из каталога", callback_data="adm:del_list")],
        [InlineKeyboardButton(text="💱 Изменить курсы валют", callback_data="adm:rates")],
        [InlineKeyboardButton(text="⬅️ В главное меню", callback_data="home")]
    ])
    if edit:
        try:
            await msg.edit_text(text, parse_mode="HTML", reply_markup=kb)
            return
        except Exception:
            pass
    await msg.answer(text, parse_mode="HTML", reply_markup=kb)


@dp.callback_query(F.data == "adm:add_item")
async def adm_add_start(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    if not await is_admin(call.from_user):
        return
    await state.set_state(AddProductState.category)
    rows = []
    for i in range(0, len(CATEGORIES_LIST), 2):
        pair = CATEGORIES_LIST[i:i + 2]
        rows.append([InlineKeyboardButton(text=c, callback_data=f"adm_cat_i:{i + j}") for j, c in enumerate(pair)])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="admin_panel")])
    await call.message.edit_text("1️⃣ <b>Выберите категорию вещи:</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(AddProductState.category, F.data.startswith("adm_cat_i:"))
async def adm_cat_btn(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    cat_idx = int(call.data.split(":")[1])
    category = CATEGORIES_LIST[cat_idx]
    await state.update_data(category=category, cat_idx=cat_idx)
    await state.set_state(AddProductState.brand)
    brands = CATALOG_STRUCTURE[category]
    rows = []
    for i in range(0, len(brands), 2):
        pair = brands[i:i + 2]
        rows.append([InlineKeyboardButton(text=b, callback_data=f"adm_br_i:{cat_idx}:{i + j}") for j, b in enumerate(pair)])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="admin_panel")])
    await call.message.edit_text(f"2️⃣ Категория: <b>{category}</b>\n<b>Выберите бренд</b> или напишите свой:", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(AddProductState.brand, F.data.startswith("adm_br_i:"))
async def adm_brand_btn(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    _, cat_idx_s, br_idx_s = call.data.split(":", 2)
    category = CATEGORIES_LIST[int(cat_idx_s)]
    brand = CATALOG_STRUCTURE[category][int(br_idx_s)]
    await state.update_data(brand=brand)
    await state.set_state(AddProductState.photo)
    await call.message.edit_text(f"3️⃣ <b>{category} | {brand}</b>\n\nОтправьте <b>фотографию вещи</b>:", parse_mode="HTML")


@dp.message(AddProductState.brand)
async def adm_brand_txt(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.update_data(brand=message.text.strip())
    await state.set_state(AddProductState.photo)
    await message.answer("3️⃣ Отправьте <b>фотографию вещи</b>:", parse_mode="HTML")


@dp.message(AddProductState.photo, F.photo)
async def adm_photo(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.update_data(photo_id=message.photo[-1].file_id)
    await state.set_state(AddProductState.name)
    await message.answer("4️⃣ <b>Введите название модели:</b>", parse_mode="HTML")


@dp.message(AddProductState.name)
async def adm_name(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.update_data(name=message.text.strip())
    await state.set_state(AddProductState.price_mdl)
    await message.answer("5️⃣ <b>Введите цену в MDL</b> (например: <code>1450</code>):", parse_mode="HTML")


@dp.message(AddProductState.price_mdl)
async def adm_price(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    try:
        price = float(message.text.strip().replace(",", "."))
    except ValueError:
        return await message.answer("⚠️ Введите число, например: <code>1450</code>", parse_mode="HTML")
    await state.update_data(price_mdl=price)
    await state.set_state(AddProductState.sizes)
    await message.answer("6️⃣ <b>Введите размеры через запятую</b> (например: <code>S, M, L, XL</code>):", parse_mode="HTML")


@dp.message(AddProductState.sizes)
async def adm_sizes(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    sizes = message.text.strip()
    data = await state.get_data()
    await state.clear()

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO products (brand, category, name, price_mdl, sizes, photo_id) VALUES (?, ?, ?, ?, ?, ?)",
            (data["brand"], data["category"], data["name"], data["price_mdl"], sizes, data["photo_id"])
        )
        await db.commit()

    price_line = await format_prices(data["price_mdl"])
    await message.answer_photo(
        photo=data["photo_id"],
        caption=(
            f"✅ <b>Вещь добавлена в бот и на сайт!</b>\n\n"
            f"📂 {data['category']} | 🏷 <b>{data['brand']}</b>\n"
            f"👕 <b>{data['name']}</b>\n"
            f"💰 {price_line}\n"
            f"📏 Размеры: <code>{sizes}</code>"
        ),
        parse_mode="HTML",
        reply_markup=main_menu_kb(admin=True)
    )


@dp.callback_query(F.data == "adm:del_list")
async def adm_del_list(call: types.CallbackQuery):
    await call.answer()
    if not await is_admin(call.from_user):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        items = await (await db.execute("SELECT id, category, brand, name, price_mdl FROM products WHERE is_active = 1 ORDER BY id DESC LIMIT 30")).fetchall()
    if not items:
        return await call.message.answer("Каталог пуст.")
    rows = [[InlineKeyboardButton(text=f"❌ {it['brand']} — {it['name']} ({int(it['price_mdl'])} MDL)", callback_data=f"adm_del:{it['id']}")] for it in items]
    rows.append([InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")])
    await call.message.edit_text("🗑 <b>Нажмите на товар для удаления:</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("adm_del:"))
async def adm_del_item(call: types.CallbackQuery):
    if not await is_admin(call.from_user):
        return
    prod_id = int(call.data.split(":")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE products SET is_active = 0 WHERE id = ?", (prod_id,))
        await db.commit()
    await call.answer("Удалено!", show_alert=True)
    await adm_del_list(call)


@dp.callback_query(F.data == "adm:rates")
async def adm_rates(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    if not await is_admin(call.from_user):
        return
    await state.set_state(RateEditState.waiting_rates)
    await call.message.edit_text("💱 Отправьте курс EUR и USD через пробел (например: <code>19.96 18.60</code>):", parse_mode="HTML")


@dp.message(RateEditState.waiting_rates)
async def adm_rates_save(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    parts = message.text.strip().replace(",", ".").split()
    if len(parts) != 2:
        return await message.answer("⚠️ Нужно два числа через пробел.")
    try:
        eur_r, usd_r = float(parts[0]), float(parts[1])
    except ValueError:
        return await message.answer("⚠️ Неверный формат.")
    await set_setting("eur_rate", str(eur_r))
    await set_setting("usd_rate", str(usd_r))
    await state.clear()
    await message.answer(f"✅ Курсы обновлены: 1 EUR = {eur_r} | 1 USD = {usd_r}")


# ================= FASTAPI + MINI APP API =================
@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if BASE_WEBHOOK_URL:
        await bot.set_webhook(f"{BASE_WEBHOOK_URL}/webhook", drop_pending_updates=True)
    yield
    await bot.session.close()


app = FastAPI(lifespan=lifespan)


@app.post("/webhook")
async def telegram_webhook(request: Request):
    data = await request.json()
    update = Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return JSONResponse({"ok": True})


@app.get("/api/catalog")
async def api_catalog():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute("SELECT * FROM products WHERE is_active = 1 ORDER BY id DESC")).fetchall()

    items = []
    for r in rows:
        p = await calc_prices(float(r["price_mdl"]))
        items.append({
            "id": r["id"],
            "brand": r["brand"],
            "category": r["category"],
            "name": r["name"],
            "sizes": [s.strip() for s in r["sizes"].split(",") if s.strip()],
            "price_mdl": p["mdl"],
            "price_eur": p["eur"],
            "price_usd": p["usd"],
            "photo_url": f"/api/photo/{r['id']}",
        })
    return JSONResponse({"categories": CATEGORIES_LIST, "items": items})


@app.get("/api/photo/{prod_id}")
async def api_photo(prod_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        row = await (await db.execute("SELECT photo_id FROM products WHERE id = ?", (prod_id,))).fetchone()
    if not row:
        return JSONResponse({"error": "not found"}, status_code=404)
    file = await bot.get_file(row[0])
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}")


@app.get("/api/check_sub")
async def api_check_sub(user_id: int = 0):
    if user_id == 0:
        return JSONResponse({"ok": True})
    for chat in (GROUP_USERNAME, SHOP_USERNAME):
        try:
            member = await bot.get_chat_member(chat_id=chat, user_id=user_id)
            if member.status in ("left", "kicked"):
                return JSONResponse({"ok": False, "missing": chat})
        except Exception as e:
            logger.warning(f"Не удалось проверить подписку в {chat}: {e}")
    return JSONResponse({"ok": True})


@app.post("/api/preorder")
async def api_preorder(request: Request):
    body = await request.json()
    prod_id = int(body.get("product_id", 0))
    size = str(body.get("size", "")).strip() or "Не указан"
    contact = str(body.get("contact", "")).strip() or "Из Mini App"
    user_id = int(body.get("user_id", 0))
    username = str(body.get("username", "")).strip()
    full_name = str(body.get("full_name", "Покупатель")).strip()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        item = await (await db.execute("SELECT * FROM products WHERE id = ?", (prod_id,))).fetchone()
        if not item:
            return JSONResponse({"ok": False, "error": "Товар не найден"}, status_code=404)

        price_text = await format_prices(float(item["price_mdl"]))
        order_id = random.randint(10000, 99999)
        await db.execute("""
            INSERT INTO preorders (order_id, user_id, username, full_name, product_id, brand, category, product_name, size, price_text, contact_info)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (order_id, user_id, username, full_name, prod_id, item["brand"], item["category"], item["name"], size, price_text, contact))
        await db.commit()

    user_link = f"@{username}" if username else (f"<a href='tg://user?id={user_id}'>{full_name}</a>" if user_id else full_name)
    caption = (
        f"🔥 <b>НОВЫЙ ПРЕДЗАКАЗ №{order_id}</b> (с сайта Mini App)\n\n"
        f"📂 Категория: <b>{item['category']}</b>\n"
        f"🏷 Бренд: <b>{item['brand']}</b>\n"
        f"👕 Товар: <b>{item['name']}</b>\n"
        f"📏 Размер: <b>{size}</b>\n"
        f"💰 Цена: {price_text}\n\n"
        f"👤 Клиент: {user_link}\n"
        f"📞 Контакт: <code>{contact}</code>"
    )
    await send_order_notifications(bot, item["photo_id"], caption)
    return JSONResponse({"ok": True, "order_id": order_id})


@app.get("/", response_class=HTMLResponse)
async def serve_mini_app():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)))