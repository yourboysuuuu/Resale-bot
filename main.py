import logging
import os
import secrets
from contextlib import asynccontextmanager

import aiosqlite
from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip().rstrip("/")
BASE_URL = (
    os.getenv("APP_URL")
    or WEBHOOK_URL
    or "https://resale-bot-k0ko.onrender.com"
).strip().rstrip("/")

raw_channel = os.getenv("ORDERS_CHANNEL_ID", "-1005978433049").strip()
try:
    ORDERS_CHANNEL_ID = int(raw_channel)
except ValueError:
    logger.error("Неверный ORDERS_CHANNEL_ID: %r — ставлю 0", raw_channel)
    ORDERS_CHANNEL_ID = 0

raw_admins = os.getenv("ADMIN_IDS", "").strip()
ADMIN_IDS: set[int] = {
    int(x.strip()) for x in raw_admins.split(",") if x.strip().isdigit()
}

SITE_URL = os.getenv("SITE_URL", BASE_URL).strip()
SHOP_URL = os.getenv("SHOP_URL", "https://t.me/resale_shop_md").strip()
REVIEWS_URL = os.getenv("REVIEWS_URL", "https://t.me/resale_shop_md").strip()
GROUP_URL = os.getenv("GROUP_URL", "https://t.me/resalee_group").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/mackenzie_junior").strip()
ADMIN_URL = f"{BASE_URL}/admin"

WELCOME_STICKER_ID = os.getenv("WELCOME_STICKER_ID", "").strip()
FORCE_DEFAULT_WELCOME = os.getenv("FORCE_DEFAULT_WELCOME", "true").strip().lower() in ("1", "true", "yes")

ADMIN_LOGIN = os.getenv("ADMIN_LOGIN", "Resale")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin777")
DB_PATH = os.getenv("DB_PATH", "clothes_shop.db")

REQUIRED_CHANNELS = ["@resalee_group", "@resale_shop_md"]
EUR_RATE = float(os.getenv("EUR_RATE", "19.5"))
USD_RATE = float(os.getenv("USD_RATE", "18.0"))

DEFAULT_WELCOME = (
    "🔥✨ Добро пожаловать в RESALE! ✨🔥\n\n"
    "Каталог, предзаказы и актуальные дропы — всё в одном месте.Хочешь такого же бота в ЛС - @stella_org\n"
    "Выбирай нужный раздел ниже 👇"
)

ADMIN_TOKENS: set[str] = set()

bot = Bot(token=BOT_TOKEN) if BOT_TOKEN else None
dp = Dispatcher()


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                brand TEXT NOT NULL,
                name TEXT NOT NULL,
                price_mdl REAL NOT NULL,
                sizes TEXT NOT NULL,
                photo_url TEXT DEFAULT ''
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT DEFAULT '',
                username TEXT DEFAULT '',
                photo_url TEXT DEFAULT '',
                is_blocked INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS preorders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER,
                product_name TEXT,
                brand TEXT,
                size TEXT,
                price_mdl REAL,
                contact TEXT,
                user_id INTEGER,
                username TEXT,
                full_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        await db.commit()


async def is_user_blocked(user_id: int) -> bool:
    if not user_id:
        return False
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT is_blocked FROM users WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
    return bool(row and row[0])


async def get_welcome_text() -> str:
    if FORCE_DEFAULT_WELCOME:
        return DEFAULT_WELCOME
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = 'welcome_text'")
        row = await cur.fetchone()
    return row[0] if row and row[0].strip() else DEFAULT_WELCOME


def build_main_menu_kb(user_id: int | None) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="🌐 Открыть сайт RESALE", web_app=WebAppInfo(url=SITE_URL))],
        [InlineKeyboardButton(text="🛍 Каталог в боте", callback_data="menu:catalog")],
        [
            InlineKeyboardButton(text="💬 Группа", url=GROUP_URL),
            InlineKeyboardButton(text="🏪 Магазин", url=SHOP_URL),
        ],
        [
            InlineKeyboardButton(text="⭐ Отзывы", url=REVIEWS_URL),
            InlineKeyboardButton(text="📦 Мои заказы", callback_data="menu:orders"),
        ],
        [InlineKeyboardButton(text="🆘 Поддержка", url=SUPPORT_URL)],
    ]
    if user_id and user_id in ADMIN_IDS:
        rows.append([InlineKeyboardButton(text="⚙️ Админ-панель", web_app=WebAppInfo(url=ADMIN_URL))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    user = message.from_user
    if user:
        full_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""
                INSERT INTO users (user_id, full_name, username)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    full_name = excluded.full_name,
                    username = excluded.username
            """, (user.id, full_name, user.username or ""))
            await db.commit()

        if await is_user_blocked(user.id):
            await message.answer("Ваш доступ к боту ограничен.")
            return

    if WELCOME_STICKER_ID:
        try:
            await message.answer_sticker(WELCOME_STICKER_ID)
        except Exception as e:
            logger.warning("Не удалось отправить стикер %s: %s", WELCOME_STICKER_ID, e)

    welcome_text = await get_welcome_text()
    kb = build_main_menu_kb(user.id if user else None)
    try:
        await message.answer(welcome_text, reply_markup=kb)
    except Exception as e:
        logger.exception("Ошибка отправки /start: %s", e)
        await message.answer(DEFAULT_WELCOME, reply_markup=kb)


@dp.callback_query(lambda c: c.data == "menu:catalog")
async def cb_catalog(callback: types.CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall(
            "SELECT id, brand, name, price_mdl FROM products ORDER BY id DESC LIMIT 15"
        )

    if not rows:
        await callback.message.answer("Каталог пока пуст. Добавь товары через админ-панель.")
        await callback.answer()
        return

    lines = ["🛍 Последние позиции в каталоге:\n"]
    for r in rows:
        lines.append(f"• {r['brand']} — {r['name']} ({r['price_mdl']} MDL)")
    await callback.message.answer("\n".join(lines))
    await callback.answer()


@dp.callback_query(lambda c: c.data == "menu:orders")
async def cb_orders(callback: types.CallbackQuery):
    uid = callback.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall(
            "SELECT id, brand, product_name, size, price_mdl FROM preorders WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (uid,),
        )

    if not rows:
        await callback.message.answer("У тебя пока нет оформленных предзаказов.")
        await callback.answer()
        return

    lines = ["📦 Твои предзаказы:\n"]
    for r in rows:
        lines.append(f"№{r['id']} — {r['brand']} {r['product_name']} ({r['size'] or '-'}) · {r['price_mdl']} MDL")
    await callback.message.answer("\n".join(lines))
    await callback.answer()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if bot and WEBHOOK_URL:
        try:
            await bot.set_webhook(f"{WEBHOOK_URL}/webhook", drop_pending_updates=True)
            logger.info("Webhook установлен: %s/webhook", WEBHOOK_URL)
        except Exception as e:
            logger.exception("Ошибка установки webhook: %s", e)
    yield
    if bot:
        await bot.session.close()


app = FastAPI(lifespan=lifespan)


class PreorderReq(BaseModel):
    product_id: int
    size: str = ""
    contact: str = ""
    user_id: int = 0
    username: str = ""
    full_name: str = ""


class LoginReq(BaseModel):
    login: str
    password: str


class CategoryReq(BaseModel):
    name: str


class ProductReq(BaseModel):
    category: str
    brand: str
    name: str
    price_mdl: float
    sizes: list[str]
    photo_url: str = ""


class BlockReq(BaseModel):
    is_blocked: bool


class WelcomeReq(BaseModel):
    text: str


def require_admin(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = authorization.removeprefix("Bearer ").strip()
    if token not in ADMIN_TOKENS:
        raise HTTPException(status_code=401, detail="Invalid token")


@app.post("/webhook")
async def telegram_webhook(request: Request):
    if not bot:
        return {"ok": False}
    data = await request.json()
    update = types.Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
async def serve_mini_app():
    if os.path.exists("index.html"):
        return FileResponse("index.html")
    return HTMLResponse("<h1>index.html не найден в корне репозитория</h1>", status_code=404)


@app.get("/admin", response_class=HTMLResponse)
async def serve_admin():
    if os.path.exists("admin.html"):
        return FileResponse("admin.html")
    return HTMLResponse("<h1>admin.html не найден в корне репозитория</h1>", status_code=404)


@app.get("/api/check_sub")
async def check_sub(user_id: int = 0):
    if user_id and await is_user_blocked(user_id):
        return {"ok": False, "missing": "доступ ограничен"}
    if not bot or not user_id:
        return {"ok": True}

    for ch in REQUIRED_CHANNELS:
        try:
            member = await bot.get_chat_member(ch, user_id)
            if member.status in ("left", "kicked"):
                return {"ok": False, "missing": ch}
        except Exception as e:
            logger.warning("Не удалось проверить подписку %s для %s: %s", ch, user_id, e)
    return {"ok": True}


@app.get("/api/catalog")
async def get_catalog():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cat_rows = await db.execute_fetchall("SELECT name FROM categories ORDER BY id ASC")
        prod_rows = await db.execute_fetchall("SELECT * FROM products ORDER BY id DESC")

    items = []
    for r in prod_rows:
        price_mdl = float(r["price_mdl"])
        sizes = [s.strip() for s in (r["sizes"] or "").split(",") if s.strip()]
        items.append({
            "id": r["id"],
            "category": r["category"],
            "brand": r["brand"],
            "name": r["name"],
            "price_mdl": int(price_mdl) if price_mdl.is_integer() else price_mdl,
            "price_eur": round(price_mdl / EUR_RATE, 1),
            "price_usd": round(price_mdl / USD_RATE, 1),
            "sizes": sizes,
            "photo_url": r["photo_url"] or "",
        })
    return {
        "categories": [r["name"] for r in cat_rows],
        "items": items,
    }


@app.post("/api/preorder")
async def create_preorder(req: PreorderReq):
    if req.user_id and await is_user_blocked(req.user_id):
        raise HTTPException(status_code=403, detail="Вы заблокированы")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM products WHERE id = ?", (req.product_id,))
        product = await cur.fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Товар не найден")

        cur = await db.execute("""
            INSERT INTO preorders
            (product_id, product_name, brand, size, price_mdl, contact, user_id, username, full_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            product["id"],
            product["name"],
            product["brand"],
            req.size,
            product["price_mdl"],
            req.contact,
            req.user_id,
            req.username,
            req.full_name,
        ))
        order_id = cur.lastrowid

        if req.user_id:
            await db.execute("""
                INSERT INTO users (user_id, full_name, username)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    full_name = excluded.full_name,
                    username = excluded.username
            """, (req.user_id, req.full_name, req.username))

        await db.commit()

    if bot and ORDERS_CHANNEL_ID:
        user_tag = f"@{req.username}" if req.username else f"ID: {req.user_id}"
        text = (
            f"🛍 Новый предзаказ №{order_id}\n\n"
            f"Вещь: {product['brand']} — {product['name']}\n"
            f"Размер: {req.size or 'не указан'}\n"
            f"Цена: {product['price_mdl']} MDL\n\n"
            f"Клиент: {req.full_name} ({user_tag})\n"
            f"Контакт: {req.contact}"
        )
        try:
            await bot.send_message(ORDERS_CHANNEL_ID, text)
        except Exception as e:
            logger.exception("Не удалось отправить заказ №%s в канал %s: %s", order_id, ORDERS_CHANNEL_ID, e)

    return {"ok": True, "order_id": order_id}


@app.post("/api/admin/login")
async def admin_login(req: LoginReq):
    if req.login == ADMIN_LOGIN and req.password == ADMIN_PASSWORD:
        token = secrets.token_hex(24)
        ADMIN_TOKENS.add(token)
        return {"ok": True, "token": token}
    raise HTTPException(status_code=401, detail="Неверный логин или пароль")


@app.get("/api/admin/welcome")
async def admin_get_welcome(authorization: str | None = Header(default=None)):
    require_admin(authorization)
    return {"text": await get_welcome_text()}


@app.post("/api/admin/welcome")
async def admin_set_welcome(req: WelcomeReq, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO settings (key, value) VALUES ('welcome_text', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (req.text.strip(),),
        )
        await db.commit()
    return {"ok": True}


@app.get("/api/admin/categories")
async def admin_get_categories(authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall("SELECT id, name FROM categories ORDER BY id DESC")
    return {"categories": [dict(r) for r in rows]}


@app.post("/api/admin/categories")
async def admin_add_category(req: CategoryReq, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (req.name.strip(),))
        await db.commit()
    return {"ok": True}


@app.delete("/api/admin/categories/{cat_id}")
async def admin_del_category(cat_id: int, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM categories WHERE id = ?", (cat_id,))
        await db.commit()
    return {"ok": True}


@app.post("/api/admin/products")
async def admin_add_product(req: ProductReq, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    sizes_str = ",".join(req.sizes)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO products (category, brand, name, price_mdl, sizes, photo_url) VALUES (?, ?, ?, ?, ?, ?)",
            (req.category, req.brand, req.name, req.price_mdl, sizes_str, req.photo_url)
        )
        await db.commit()
    return {"ok": True}


@app.delete("/api/admin/products/{prod_id}")
async def admin_del_product(prod_id: int, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM products WHERE id = ?", (prod_id,))
        await db.commit()
    return {"ok": True}


@app.get("/api/admin/users")
async def admin_get_users(authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall("SELECT * FROM users ORDER BY rowid DESC")
    return {"users": [dict(r) for r in rows]}


@app.post("/api/admin/users/{user_id}/block")
async def admin_block_user(user_id: int, req: BlockReq, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET is_blocked = ? WHERE user_id = ?", (1 if req.is_blocked else 0, user_id))
        await db.commit()
    return {"ok": True}


@app.get("/api/admin/orders")
async def admin_get_orders(authorization: str | None = Header(default=None)):
    require_admin(authorization)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall("SELECT * FROM preorders ORDER BY id DESC LIMIT 100")
    return {"orders": [dict(r) for r in rows]}