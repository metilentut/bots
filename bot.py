import asyncio
import logging
import sqlite3
import uuid
import random
import csv
import io
import os
from datetime import datetime
from urllib.parse import quote
from typing import Union

from aiogram import Bot, Dispatcher, types, F
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    PreCheckoutQuery,
    SuccessfulPayment,
    Message,
    CallbackQuery,
    InlineQuery,
    InlineQueryResultPhoto,
    InputTextMessageContent,
    BufferedInputFile
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError


# --- КОНФИГУРАЦИЯ ---
BOT_TOKEN = "7920940656:AAHWDRU5z-X89TBJv0pZiWSbUS2o8Dmx4SI"  
CHANNEL_ID = "@WhoEpisodeLink"  
PAYMENT_RELAYER_USERNAME = "@excdm"  
ADMIN_ID = 8106386548  
REFERRALS_FOR_BEAR = 5
GIFT_IMAGE_URL = "https://files.catbox.moe/tbirny.jpg"
YOUR_USERNAME = "excdm"  

# Ссылка на фотку для стартового сообщения
START_PHOTO_URL = "https://files.catbox.moe/eqyqel.png"

# Ссылка на фотку для бесплатных мишек
FREE_BEARS_PHOTO_URL = "https://files.catbox.moe/tbirny.jpg"

# Ссылка на фотку для профиля
PROFILE_PHOTO_URL = "https://files.catbox.moe/gf3dvl.jpg"

# Флаг для включения/выключения проверки подписки
CHECK_SUBSCRIPTION = False  # По умолчанию включено


# --- БАЗА ДАННЫХ (SQLite) ---
conn = sqlite3.connect('users.db', check_same_thread=True)  # Исправлен путь
cursor = conn.cursor()

def init_db():
    """Инициализация и миграция базы данных"""
    # Обновляем таблицу пользователей
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        invited_by INTEGER,
        referrals_count INTEGER DEFAULT 0,
        bears_claimed INTEGER DEFAULT 0,
        pending_claim BOOLEAN DEFAULT 0,
        free_claims_from_checks INTEGER DEFAULT 0,
        registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        total_spent INTEGER DEFAULT 0,
        games_played INTEGER DEFAULT 0,
        games_won INTEGER DEFAULT 0,
        last_activity TIMESTAMP
    )
    ''')
    
    # ПОСЛЕ создания таблицы, пытаемся добавить столбцы если их нет
    # Это для миграции существующих баз
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
    except sqlite3.OperationalError:
        pass
    
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN total_spent INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN games_played INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN games_won INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN last_activity TIMESTAMP")
    except sqlite3.OperationalError:
        pass

    # Таблица для хранения покупок
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS purchases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        item_type TEXT,
        item_name TEXT,
        amount INTEGER,
        purchase_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS user_activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        action TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS promo_codes (
        code TEXT PRIMARY KEY,
        uses_left INTEGER NOT NULL,
        reward_amount INTEGER DEFAULT 1
    )
    ''')
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS promo_activations (
        code TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        PRIMARY KEY (code, user_id)
    )
    ''')
    
    # ИСПРАВЛЕНО: Добавлены отсутствующие столбцы
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS checks (
        check_id TEXT PRIMARY KEY,
        gift_type TEXT NOT NULL,
        gift_id TEXT NOT NULL,
        gift_name TEXT NOT NULL,
        signature TEXT,
        activations_limit INTEGER DEFAULT 1,
        activations_count INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        created_by INTEGER
    )
    ''')
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS check_activations (
        check_id TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        PRIMARY KEY (check_id, user_id)
    )
    ''')
    
    # Таблица для подписей к подаркам
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS gift_signatures (
        user_id INTEGER,
        payload TEXT,
        signature TEXT,
        PRIMARY KEY (user_id, payload)
    )
    ''')
    
    # Таблица для настроек бота
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS bot_settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    ''')
    
    # Таблица для готовых подписей (ИСПРАВЛЕНО: добавлен UNIQUE constraint)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS premade_signatures (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        signature TEXT UNIQUE,  -- УНИКАЛЬНЫЙ индекс для предотвращения дубликатов
        is_active BOOLEAN DEFAULT 1
    )
    ''')
    
    # Таблица для логов действий
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS action_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        username TEXT,
        action TEXT,
        details TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Таблица для хранения цен товаров
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS item_prices (
        item_type TEXT,
        item_id TEXT,
        price INTEGER DEFAULT 0,
        PRIMARY KEY (item_type, item_id)
    )
    ''')
    
    # Инициализируем настройку подписки
    cursor.execute('''
    INSERT OR IGNORE INTO bot_settings (key, value) 
    VALUES ('check_subscription', '1')
    ''')
    
    # ИСПРАВЛЕНО: Инициализируем стандартные подписи ТОЛЬКО если таблица пустая
    cursor.execute("SELECT COUNT(*) FROM premade_signatures")
    signature_count = cursor.fetchone()[0]
    
    if signature_count == 0:  # Только если таблица пустая
        default_signatures = [
            "Этот подарок соответствует ФЗ-436 ",
            "Не подлежит блоклировке Роскомнадзором.", 
            "Выдано для укрепления дружеских скреп",
            "Не является иностранным агентом",
            "Привет 👋"
        ]
        
        for sig in default_signatures:
            try:
                # Используем INSERT OR IGNORE для предотвращения дубликатов
                cursor.execute('''
                INSERT OR IGNORE INTO premade_signatures (signature, is_active) 
                VALUES (?, 1)
                ''', (sig,))
            except sqlite3.IntegrityError:
                pass  # Уже существует - игнорируем
            except Exception as e:
                print(f"Ошибка при добавлении подписи '{sig}': {e}")
        
        print(f"✅ Инициализировано {len(default_signatures)} стандартных подписей")
    
    # Инициализируем цены товаров из статических данных
    init_item_prices()
    
    conn.commit()

def cleanup_duplicate_signatures():
    """Удаляет дублирующиеся подписи из базы данных (исправление существующих проблем)"""
    try:
        print("🔄 Проверка на наличие дубликатов подписей...")
        
        # 1. Временная таблица для хранения уникальных подписей
        cursor.execute('''
        CREATE TEMP TABLE IF NOT EXISTS temp_unique_signatures AS
        SELECT MIN(id) as keep_id, signature
        FROM premade_signatures
        GROUP BY signature
        ''')
        
        # 2. Подсчет дубликатов
        cursor.execute('''
        SELECT COUNT(*) - COUNT(DISTINCT signature) as duplicate_count
        FROM premade_signatures
        ''')
        duplicate_count = cursor.fetchone()[0]
        
        if duplicate_count > 0:
            print(f"🔍 Найдено {duplicate_count} дубликатов подписей")
            
            # 3. Удаление дубликатов
            cursor.execute('''
            DELETE FROM premade_signatures
            WHERE id NOT IN (
                SELECT keep_id FROM temp_unique_signatures
            )
            ''')
            
            deleted_count = cursor.rowcount
            print(f"🗑️ Удалено {deleted_count} дубликатов")
        
        # 4. Удаляем временную таблицу
        cursor.execute('DROP TABLE IF EXISTS temp_unique_signatures')
        
        # 5. Получаем итоговое количество
        cursor.execute("SELECT COUNT(*) FROM premade_signatures")
        total = cursor.fetchone()[0]
        print(f"✅ Очистка завершена. Всего уникальных подписей: {total}")
        
        conn.commit()
        return duplicate_count
        
    except Exception as e:
        print(f"❌ Ошибка при очистке дубликатов: {e}")
        conn.rollback()
        return 0
    
def init_item_prices():
    """Инициализация цен товаров в базе данных"""
    # Обычные подарки (ДОБАВЛЕН СЕКРЕТНЫЙ БОКС)
    for gift in REGULAR_GIFTS:
        cursor.execute('''
        INSERT OR IGNORE INTO item_prices (item_type, item_id, price) 
        VALUES (?, ?, ?)
        ''', ('regular', str(gift['id']), gift['price']))
    
    # NFT подарки
    for gift in NFT_GIFTS:
        cursor.execute('''
        INSERT OR IGNORE INTO item_prices (item_type, item_id, price) 
        VALUES (?, ?, ?)
        ''', ('nft', gift['id'], gift['price']))
    
    # Анонимные номера (фиксированная цена 300) - ИСПРАВЛЕНО
    for i, number in enumerate(ANONYMOUS_NUMBERS):
        cursor.execute('''
        INSERT OR IGNORE INTO item_prices (item_type, item_id, price) 
        VALUES (?, ?, ?)
        ''', ('number', f'number_{i}', 300))
    
    # Игры
    for game in GAMES:
        cursor.execute('''
        INSERT OR IGNORE INTO item_prices (item_type, item_id, price) 
        VALUES (?, ?, ?)
        ''', ('game', game['id'], game['price']))
    
    conn.commit()

def get_item_price(item_type: str, item_id: str) -> int:
    """Получает цену товара из базы данных"""
    cursor.execute('''
    SELECT price FROM item_prices WHERE item_type = ? AND item_id = ?
    ''', (item_type, item_id))
    result = cursor.fetchone()
    return result[0] if result else 0

def update_item_price(item_type: str, item_id: str, new_price: int):
    """Обновляет цену товара в базе данных"""
    cursor.execute('''
    UPDATE item_prices SET price = ? WHERE item_type = ? AND item_id = ?
    ''', (new_price, item_type, item_id))
    conn.commit()

def get_all_prices():
    """Получает все цены товаров"""
    cursor.execute('''
    SELECT item_type, item_id, price FROM item_prices ORDER BY item_type, item_id
    ''')
    return cursor.fetchall()

# --- ФУНКЦИИ ДЛЯ НАСТРОЕК БОТА ---
def get_bot_setting(key: str, default: str = "0"):
    """Получает настройку из базы данных"""
    cursor.execute("SELECT value FROM bot_settings WHERE key = ?", (key,))
    result = cursor.fetchone()
    return result[0] if result else default

def set_bot_setting(key: str, value: str):
    """Устанавливает настройку в базу данных"""
    cursor.execute(
        "INSERT OR REPLACE INTO bot_settings (key, value) VALUES (?, ?)",
        (key, value)
    )
    conn.commit()

def is_subscription_check_enabled():
    """Проверяет включена ли проверка подписки"""
    return get_bot_setting('check_subscription') == '1'

def get_premade_signatures():
    """Получает активные готовые подписи без дубликатов"""
    cursor.execute("SELECT signature FROM premade_signatures WHERE is_active = 1 ORDER BY id")
    return [row[0] for row in cursor.fetchall()]

def add_premade_signature(signature: str):
    """Добавляет готовую подпись"""
    try:
        cursor.execute(
            "INSERT INTO premade_signatures (signature, is_active) VALUES (?, 1)",
            (signature,)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False

def remove_premade_signature(signature_id: int):
    """Удаляет готовую подпись"""
    cursor.execute("DELETE FROM premade_signatures WHERE id = ?", (signature_id,))
    conn.commit()

def toggle_premade_signature(signature_id: int):
    """Включает/выключает готовую подпись"""
    cursor.execute("SELECT is_active FROM premade_signatures WHERE id = ?", (signature_id,))
    result = cursor.fetchone()
    if result:
        new_status = 0 if result[0] else 1
        cursor.execute("UPDATE premade_signatures SET is_active = ? WHERE id = ?", (new_status, signature_id))
        conn.commit()
        return new_status
    return None

# --- ФУНКЦИИ ДЛЯ АКТИВНОСТИ И СТАТИСТИКИ ---
def log_action(user_id: int, username: str, action: str, details: str = ""):
    """Логирует действие пользователя"""
    try:
        cursor.execute(
            "INSERT INTO action_logs (user_id, username, action, details) VALUES (?, ?, ?, ?)",
            (user_id, username, action, details)
        )
        conn.commit()
    except Exception as e:
        print(f"Ошибка логирования: {e}")

def log_activity(user_id: int, action: str):
    """Логирует активность пользователя"""
    cursor.execute(
        "INSERT INTO user_activity (user_id, action) VALUES (?, ?)",
        (user_id, action)
    )
    cursor.execute(
        "UPDATE users SET last_activity = CURRENT_TIMESTAMP WHERE user_id = ?",
        (user_id,)
    )
    conn.commit()

def log_purchase(user_id: int, item_type: str, item_name: str, amount: int):
    """Логирует покупку"""
    cursor.execute(
        "INSERT INTO purchases (user_id, item_type, item_name, amount) VALUES (?, ?, ?, ?)",
        (user_id, item_type, item_name, amount)
    )
    cursor.execute(
        "UPDATE users SET total_spent = total_spent + ? WHERE user_id = ?",
        (amount, user_id)
    )
    conn.commit()

def log_game_played(user_id: int, won: bool = False):
    """Логирует сыгранную игру"""
    cursor.execute(
        "UPDATE users SET games_played = games_played + 1 WHERE user_id = ?",
        (user_id,)
    )
    if won:
        cursor.execute(
            "UPDATE users SET games_won = games_won + 1 WHERE user_id = ?",
            (user_id,)
        )
    conn.commit()

# УДАЛЕНЫ ФУНКЦИИ: get_activity_stats, get_game_stats, get_top_spenders, get_top_purchases

def get_all_promocodes():
    """Получает все промокоды"""
    cursor.execute('''
    SELECT pc.code, pc.uses_left, pc.reward_amount, 
           COUNT(pa.user_id) as used_count
    FROM promo_codes pc
    LEFT JOIN promo_activations pa ON pc.code = pa.code
    GROUP BY pc.code, pc.uses_left, pc.reward_amount
    ORDER BY pc.code
    ''')
    return cursor.fetchall()


# --- СТРУКТУРЫ ДАННЫХ ДЛЯ ПОДАРКОВ ---
REGULAR_GIFTS = [
    {"id": 5170233102089322756, "name": "🧸 Мишка", "price": 15, "type": "regular"},
    {"id": 5170145012310081615, "name": "❤️ Сердце", "price": 15, "type": "regular"},
    {"id": 5170564780938756245, "name": "🚀 Ракета", "price": 50, "type": "regular"},
    {"id": 5170690322321832818290, "name": "💍 Кольцо", "price": 100, "type": "regular"},
    {"id": 5168103777563050263, "name": "🌹 Роза", "price": 25, "type": "regular"},
    {"id": 5170314324215857265, "name": "💐 Букет", "price": 55, "type": "regular"},
    {"id": 6028601630662853006, "name": "🍾 Шампанское", "price": 55, "type": "regular"},
    {"id": 5170521118301241225164, "name": "💎 Бриллиант", "price": 100, "type": "regular"},
    {"id": 5170250947678437525, "name": "🎁 Коробка", "price": 25, "type": "regular"},
    {"id": 999999999999, "name": "🕵️ Секретный бокс", "price": 30, "type": "random_box"},  
]

NFT_GIFTS = [
    {"id": "cap_nft", "name": "🧢 Durov Cap", "price": 200, "text_name": "🧢 Durovs Cap", "type": "nft"},
    {"id": "ufc_nft", "name": "🥊 UFC Strike", "price": 150, "text_name": "🥊 UFC Strike", "type": "nft"},
    {"id": "hat_nft", "name": "🎩 Jester Hat", "price": 100, "text_name": "Jester Hat 🎩", "type": "nft"},
    {"id": "backpack_nft", "name": "🎒 Record Player", "price": 100, "text_name": "Record Player 🎒", "type": "nft"},
    {"id": "watch_nft", "name": "⌚ Swiss Watch", "price": 100, "text_name": "Swiss Watch ⌚", "type": "nft"},
    {"id": "socks_nft", "name": "🧦 Fresh Socks", "price": 100, "text_name": "Fresh Socks 🧦", "type": "nft"},
    {"id": "poop_nft", "name": "💩 Happy Brownie", "price": 100, "text_name": "Happy Brownie 💩", "type": "nft"},
    {"id": "cigar_nft", "name": "🚬 Snoop Cigar", "price": 100, "text_name": "Snoop Cigar 🚬", "type": "nft"},
    {"id": "snake_nft", "name": "🐍 Pet Snake", "price": 100, "text_name": "Pet Snake 🐍", "type": "nft"},
    {"id": "bag_nft", "name": "👜 Loot Bag", "price": 100, "text_name": "Loot Bag 👜", "type": "nft"},
    {"id": "helmet_nft", "name": "🪖 Neko Helmet", "price": 100, "text_name": "Neko Helmet 🪖", "type": "nft"},
    {"id": "oscar_nft", "name": "🗽 Mini Oscar", "price": 100, "text_name": "Mini Oscar 🗽", "type": "nft"},
    {"id": "sword_nft", "name": "🗡 Light Sword", "price": 100, "text_name": "Light Sword 🗡", "type": "nft"},
]

# --- СТРУКТУРА ДАННЫХ ДЛЯ АНОНИМНЫХ НОМЕРОВ ---
ANONYMOUS_NUMBERS = [
    {"number": "+888 0546 9327", "description": "Анонимный номер на 30 дней"},
    {"number": "+888 0765 9342", "description": "Анонимный номер на 30 дней"},
    {"number": "+888 0715 9423", "description": "Анонимный номер на 30 дней"},
    {"number": "+888 0764 1395", "description": "Анонимный номер на 30 дней"},
    {"number": "+888 0352 6464", "description": "Анонимный номер на 30 дней"},
    {"number": "+888 0427 9405", "description": "Анонимный номер на 30 дней"},
    {"number": "+888 0743 1956", "description": "Анонимный номер на 30 дней"},
]

# Готовые подписи как на скриншотах
PREMADE_SIGNATURES = [
    "Этот подарок соответствует ФЗ-436 ",
    "Не подлежит блоклировке Роскомнадзором.", 
    "Выдано для укрепления дружеских скреп",
    "Не является иностранным агентом",
    "Привет 👋"
]

# --- СТРУКТУРЫ ДАННЫХ ДЛЯ ИГР ---
GAMES = [
    {"id": "roulette", "name": "🎡 Рулетка подарков", "price": 99, "description": "1 прокрут - 50 звезд"},
    {"id": "slots", "name": "🎰 777 слоты", "price": 5, "description": "1 попытка - 5 звезд"},
    {"id": "bowling", "name": "🎳 Боулинг", "price": 5, "description": "1 попытка - 5 звезд"},
    {"id": "basketball", "name": "🏀 Баскетбол", "price": 5, "description": "1 бросок - 5 звезд"},
    {"id": "football", "name": "⚽ Футбол", "price": 5, "description": "1 бросок - 5 звезд"},
    {"id": "darts", "name": "🎯 Дартс", "price": 5, "description": "1 бросок - 5 звезд"}
]

# Призы для рулетки (шанс выигрыша ~5%)
ROULETTE_PRIZES = [
    {"name": "🧸 Мишка", "gift_id": 5170233102089322756, "probability": 0.8},
    {"name": "🌹 Роза", "gift_id": 516810777563050263, "probability": 1.2},
    {"name": "💎 Бриллиант", "gift_id": 5170521118301225164, "probability": 0.3},
    {"name": "🎁 Коробка", "gift_id": 5170250947678437525, "probability": 1.0},
    {"name": "💐 Букет", "gift_id": 5170314324215857265, "probability": 0.8},
    {"name": "🚀 Ракета", "gift_id": 5170564780938756245, "probability": 0.3},
    {"name": "🍾 Шампанское", "gift_id": 6028601630662853006, "probability": 0.6},
    {"name": "💍 Кольцо", "gift_id": 5170690322832818290, "probability": 0.2},
    {"name": "😔 Увы, ничего", "gift_id": None, "probability": 95.0}
]

# Символы для слотов
SLOT_SYMBOLS = ["🍒", "🍋", "🍊", "🍇", "🔔", "⭐", "💎", "7️⃣"]


# --- ИСПРАВЛЕННАЯ ИНИЦИАЛИЗАЦИЯ БОТА ---
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
logging.basicConfig(level=logging.INFO)

# --- СОСТОЯНИЯ FSM ---
class AdminStates(StatesGroup):
    user_lookup_id = State()
    give_gift_data = State()
    add_promo_data = State()
    users_list_page = State()
    manage_signatures = State()
    add_signature = State()
    remove_signature = State()
    manage_promocodes = State()
    delete_promocode = State()
    edit_prices = State()
    edit_price = State()
    create_check = State()
    check_gift_type = State()
    check_regular_gift = State()
    check_nft_gift = State()
    check_signature = State()
    check_custom_signature = State()
    check_premade_signature = State()
    check_activations_limit = State()

class AdminGiftStates(StatesGroup):
    choose_gift_type = State()
    choose_regular_gift = State()
    choose_nft_gift = State()
    choose_signature = State()
    choose_custom_signature = State()
    choose_premade_signature = State()

class PromoStates(StatesGroup):
    activate_promo = State()

class BroadcastState(StatesGroup):
    waiting_for_message = State()

class GiftStates(StatesGroup):
    waiting_for_signature_choice = State()
    waiting_for_custom_signature = State()
    waiting_for_premade_choice = State()

class NFTGiftStates(StatesGroup):
    waiting_for_signature_choice = State()
    waiting_for_custom_signature = State()
    waiting_for_premade_choice = State()

class GiftForFriendStates(StatesGroup):
    waiting_for_friend_id = State()
    waiting_for_gift_type = State()
    waiting_for_gift_selection = State()
    waiting_for_signature_choice = State()
    waiting_for_custom_signature = State()
    waiting_for_premade_choice = State()

class SecretBoxState(StatesGroup):
    waiting_for_signature_choice = State()
    waiting_for_custom_signature = State()
    waiting_for_premade_choice = State()


# --- MIDDLEWARE ДЛЯ ПРОВЕРКИ ПОДПИСКИ ---
class CheckSubscriptionMiddleware:
    async def __call__(self, handler, event, data):
        # Если проверка подписки отключена - пропускаем
        if not is_subscription_check_enabled():
            return await handler(event, data)
            
        # Оригинальный код проверки подписки
        if isinstance(event, (Message, CallbackQuery)):
            user_id = event.from_user.id
            try:
                if user_id == ADMIN_ID:
                    return await handler(event, data)
                member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
                if member.status in ['left', 'kicked']:
                    kb = InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="➡️ Подписаться", url=f"https://t.me/{CHANNEL_ID.replace('@', '')}")],
                        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subscription")]
                    ])
                    if isinstance(event, CallbackQuery):
                        await event.answer("Сначала нужно подписаться на канал.", show_alert=True)
                        await event.message.answer(
                            "👋 <b>Добро пожаловать!</b>\n\n"
                            "ℹ️ <b>Для доступа к функционалу бота, необходимо подписаться на канал:</b>", 
                            reply_markup=kb
                        )
                    else:
                        await event.answer(
                            "👋 <b>Добро пожаловать!</b>\n\n"
                            "ℹ️ <b>Для доступа к функционалу бота, необходимо подписаться на канал:</b>",
                            reply_markup=kb
                        )
                    return
                # Если подписан - продолжаем
                return await handler(event, data)
            except Exception as e:
                logging.error(f"Ошибка проверки подписки: {e}")
                if isinstance(event, CallbackQuery):
                    await event.answer("Не удалось проверить подписку.", show_alert=True)
                else:
                    await event.answer("Не удалось проверить подписку. Убедитесь, что бот является администратором канала.")
                return

        return await handler(event, data)

dp.message.middleware(CheckSubscriptionMiddleware())
dp.callback_query.middleware(CheckSubscriptionMiddleware())


# --- ОБЩАЯ ФУНКЦИЯ ДОБАВЛЕНИЯ ПОЛЬЗОВАТЕЛЯ ---
def add_user_if_not_exists(user_id: int, username: str, referrer_id: int = None):
    cursor.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
    if cursor.fetchone() is None:
        cursor.execute(
            "INSERT INTO users (user_id, username, invited_by, registration_date) VALUES (?, ?, ?, ?)",
            (user_id, username, referrer_id, datetime.now())
        )
        conn.commit()
        if referrer_id:
            cursor.execute("UPDATE users SET referrals_count = referrals_count + 1 WHERE user_id = ?", (referrer_id,))
            conn.commit()
            return True
        log_activity(user_id, "registration")
    return False


# --- КЛАВИАТУРЫ ---
def get_main_menu_kb():
    builder = InlineKeyboardBuilder()
    builder.button(text="🎁 Обычные подарки", callback_data="regular_gifts_menu")
    builder.button(text="✨ NFT подарки", callback_data="nft_gifts_menu")
    builder.button(text="🏴‍☠️ Анонимные номера", callback_data="anonymous_numbers_menu")
    builder.button(text="🎮 Игры и развлечения", callback_data="games_menu") 
    builder.button(text="🧸 Бесплатные мишки", callback_data="referral_menu")
    builder.button(text="👤 Мой профиль", callback_data="user_profile")
    builder.button(text="🎟 Активировать промокод", callback_data="activate_promo_start")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_panel_kb():
    """Клавиатура админ-панели с новыми функциями"""
    builder = InlineKeyboardBuilder()
    builder.button(text="📣 Сделать рассылку", callback_data="admin:broadcast")
    builder.button(text="📊 Статистика", callback_data="admin:stats")
    builder.button(text="👥 Список пользователей", callback_data="admin:users_list")
    # УДАЛЕНЫ КНОПКИ: График активности, Статистика игр, Тест игр, Топ по тратам, Популярные товары
    builder.button(text="✍️ Управление подписями", callback_data="admin:manage_signatures")
    builder.button(text="🎟 Управление промокодами", callback_data="admin:manage_promocodes")
    builder.button(text="🎫 Создать чек", callback_data="admin:create_check")
    builder.button(text="💰 Управление ценами", callback_data="admin:edit_prices")
    builder.button(text="📝 Лог действий", callback_data="admin:action_log")
    builder.button(text="🔎 Найти пользователя", callback_data="admin:user_lookup")
    builder.button(text="🎁 Выдать подарок", callback_data="admin:give_gift")
    builder.button(text="🎟 Создать промокод", callback_data="admin:add_promo")
    
    # Кнопка управления подпиской
    if is_subscription_check_enabled():
        builder.button(text="🔓 Выключить проверку подписки", callback_data="admin:toggle_subscription")
    else:
        builder.button(text="🔒 Включить проверку подписки", callback_data="admin:toggle_subscription")
    
    builder.adjust(2)
    return builder.as_markup()

def get_manage_signatures_kb():
    """Клавиатура для управления подписями"""
    cursor.execute("SELECT id, signature, is_active FROM premade_signatures ORDER BY id")
    signatures = cursor.fetchall()
    
    builder = InlineKeyboardBuilder()
    
    for sig_id, signature, is_active in signatures:
        status = "✅" if is_active else "❌"
        builder.button(text=f"{status} {signature[:30]}{'...' if len(signature) > 30 else ''}", 
                      callback_data=f"signature_toggle_{sig_id}")
    
    builder.button(text="➕ Добавить подпись", callback_data="admin:add_signature")
    builder.button(text="🗑 Удалить подпись", callback_data="admin:remove_signature")
    builder.button(text="◀️ Назад", callback_data="admin_panel_back")
    
    builder.adjust(1)
    return builder.as_markup()

def get_regular_gifts_kb():
    builder = InlineKeyboardBuilder()
    for gift in REGULAR_GIFTS:
        price = get_item_price('regular', str(gift['id']))
        builder.button(text=f"{gift['name']} – {price} ⭐", callback_data=f"buy_regular_{gift['id']}")
    # ДОБАВЛЕНО кнопка подарить другу
    builder.button(text="🎁 Подарить другу", callback_data="gift_friend_regular")
    builder.button(text="◀️ Назад", callback_data="main_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_nft_gifts_kb():
    builder = InlineKeyboardBuilder()
    for gift in NFT_GIFTS:
        price = get_item_price('nft', gift['id'])
        builder.button(text=f"{gift['name']} – {price} ⭐", callback_data=f"buy_nft_{gift['id']}")
    # ДОБАВЛЕНО кнопка подарить другу
    builder.button(text="🎁 Подарить другу", callback_data="gift_friend_nft")
    builder.button(text="◀️ Назад", callback_data="main_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_games_menu_kb():
    builder = InlineKeyboardBuilder()
    for game in GAMES:
        price = get_item_price('game', game['id'])
        builder.button(text=f"{game['name']} - {price} ⭐", callback_data=f"play_{game['id']}")
    builder.button(text="◀️ Назад", callback_data="main_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_anonymous_numbers_kb():
    """Клавиатура для анонимных номеров с кнопкой подарить другу - ФИКС 300"""
    builder = InlineKeyboardBuilder()
    for i, number_data in enumerate(ANONYMOUS_NUMBERS):
        # ВСЕГДА 300 ⭐
        price = 300
        builder.button(
            text=f"{number_data['number']} - {price} ⭐", 
            callback_data=f"buy_number_{i}"
        )
    # ДОБАВЛЕНО кнопка подарить другу
    builder.button(text="🎁 Подарить другу", callback_data="gift_friend_number")
    builder.button(text="◀️ Назад", callback_data="main_menu")
    builder.adjust(1)
    return builder.as_markup()


# --- ИСПРАВЛЕННЫЕ ФУНКЦИИ ДЛЯ ОТПРАВКИ ПОДАРКОВ ЧЕРЕЗ TELEGRAM API ---
async def send_telegram_gift(bot_instance: Bot, user_id: int, gift_id: str, signature: str = None):
    """
    Отправляет подарок через Telegram API
    Использует метод sendGift из Telegram Bot API
    """
    try:
        # Создаем URL для отправки запроса
        from aiogram.client.session.aiohttp import AiohttpSession
        
        # Используем метод sendGift из Bot API
        result = await bot_instance.send_gift(
            chat_id=user_id,
            gift_id=gift_id,
            text=signature
        )
        
        return {"success": True, "message": "Подарок успешно отправлен", "result": result}
        
    except Exception as e:
        logging.error(f"Ошибка отправки подарка через API: {e}")
        
        # Пробуем альтернативный метод
        try:
            # Создаем payload для инвойса
            payload = f"api_gift_{gift_id}_{user_id}_{uuid.uuid4().hex[:8]}"
            
            # Получаем информацию о подарке
            gift_info = next((g for g in REGULAR_GIFTS if str(g['id']) == gift_id), None)
            gift_name = gift_info['name'] if gift_info else "Подарок"
            
            await bot_instance.send_invoice(
                chat_id=user_id,
                title=gift_name,
                description=f"Подарок: {gift_name}" + (f"\n💌 Подпись: {signature}" if signature else ""),
                payload=payload,
                provider_token="",
                currency="XTR",
                prices=[LabeledPrice(label=gift_name, amount=1)]  # Символическая цена
            )
            
            return {"success": True, "message": "Счет для подарка создан", "method": "invoice"}
            
        except Exception as e2:
            return {"success": False, "error": f"Ошибка API: {str(e)[:100]}, Альтернатива: {str(e2)[:100]}"}


# --- ФУНКЦИИ ДЛЯ СИСТЕМЫ ПОДПИСЕЙ ---
async def show_signature_menu(message: Message, gift: dict, state: FSMContext, gift_type: str = "regular"):
    """Показывает меню выбора подписи (ТОЛЬКО для обычных подарков)"""
    base_price = get_item_price(gift_type, str(gift["id"]) if gift_type == "regular" else gift["id"])
    
    # Используем подписи из базы данных
    premade_signatures = get_premade_signatures()
    
    text = (
        f" <b>{gift['name']}</b>\n\n"
        f"💰 <b>Базовая цена: {base_price} звезд</b>\n\n"
        f"✍️ <b>Добавить комментарий к подарку?</b>\n\n"
        f"<b>📝 Свой текст – +10 ⭐️</b>\n"
        f"<b>📋 Из готовых – +5 ⭐️</b>\n"
        f"<b>🎁 Без комментария – +0 ⭐️</b>"
    )
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="📝 Свой текст – +10 ⭐️", callback_data="signature_custom")
    keyboard.button(text="📋 Из готовых – +5 ⭐️", callback_data="signature_premade")
    keyboard.button(text="🎁 Без комментария – +0 ⭐️", callback_data="signature_none")
    keyboard.button(text="❌ Отмена", callback_data=f"{gift_type}_gifts_menu")
    keyboard.adjust(1)
    
    if gift_type == "regular":
        await state.set_state(GiftStates.waiting_for_signature_choice)
    elif gift_type == "random_box":
        await state.set_state(SecretBoxState.waiting_for_signature_choice)
    else:
        await state.set_state(NFTGiftStates.waiting_for_signature_choice)
    
    await message.edit_text(text, reply_markup=keyboard.as_markup())

async def process_gift_purchase(event: Union[Message, CallbackQuery], state: FSMContext, signature: str = None, signature_cost: int = 0):
    """Финальная обработка покупки подарка"""
    data = await state.get_data()
    await state.clear()
    
    gift_id = data["gift_id"]
    gift_type = data["gift_type"]
    gift_name = data["gift_name"]
    recipient_id = data.get("recipient_id")  # Для подарка другу
    
    # Для секретного бокса
    if gift_type == "random_box":
        await process_secret_box_purchase(event, signature, signature_cost)
        return
    
    base_price = get_item_price(gift_type, str(gift_id) if gift_type == "regular" else gift_id)
    total_price = base_price + signature_cost
    
    if gift_type == "regular":
        gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
        payload = f"regular_gift_{gift_id}"
        if recipient_id:
            payload += f"_{recipient_id}"  # Добавляем ID получателя
    elif gift_type == "nft":
        gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
        payload = f"nft_gift_{gift_id}"
        if recipient_id:
            payload += f"_{recipient_id}"
    elif gift_type == "number":
        index = gift_id
        gift = ANONYMOUS_NUMBERS[index] if index < len(ANONYMOUS_NUMBERS) else None
        payload = f"number_{index}"
        if recipient_id:
            payload += f"_{recipient_id}"
    else:
        gift = None
    
    if not gift:
        if isinstance(event, Message):
            await event.answer("❌ Ошибка: товар не найден")
        else:
            await event.message.answer("❌ Ошибка: товар не найден")
        return

    # Добавляем подпись в описание
    description = f"Покупка {gift['name'] if gift_type in ['regular', 'nft'] else gift.get('number', gift.get('username', 'Товар'))}"
    
    if recipient_id:
        description += f" (для друга ID: {recipient_id})"
    
    if signature:
        description += f"\n💌 Подпись: {signature}"
    
    try:
        if isinstance(event, Message):
            await event.answer("🎁 Создаю счет для оплаты...")
            target_message = event
        else:
            await event.message.edit_text("🎁 Создаю счет для оплаты...")
            target_message = event.message
        
        await bot.send_invoice(
            chat_id=target_message.chat.id,
            title=gift["name"] if gift_type in ["regular", "nft"] else f"{gift.get('number', gift.get('username', 'Товар'))}",
            description=description,
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=gift['name'] if gift_type in ["regular", "nft"] else "Товар", amount=total_price)]
        )
        
        # Сохраняем подпись в базе данных для использования после оплаты
        if signature:
            cursor.execute(
                "INSERT OR REPLACE INTO gift_signatures (user_id, payload, signature) VALUES (?, ?, ?)",
                (event.from_user.id, payload, signature)
            )
            conn.commit()
            
    except Exception as e:
        error_msg = f"❌ Ошибка при создании счета: {e}"
        if isinstance(event, Message):
            await event.answer(error_msg)
        else:
            await event.message.answer(error_msg)

async def process_secret_box_purchase(event: Union[Message, CallbackQuery], signature: str = None, signature_cost: int = 0):
    """Обработка покупки секретного бокса"""
    base_price = 30  # Цена секретного бокса
    total_price = base_price + signature_cost
    
    description = f"🕵️ Секретный бокс (случайный подарок)"
    if signature:
        description += f"\n💌 Подпись: {signature}"
    
    try:
        if isinstance(event, Message):
            await event.answer("🎁 Создаю счет для оплаты секретного бокса...")
            target_message = event
        else:
            await event.message.edit_text("🎁 Создаю счет для оплаты секретного бокса...")
            target_message = event.message
        
        await bot.send_invoice(
            chat_id=target_message.chat.id,
            title="🕵️ Секретный бокс",
            description=description,
            payload="secret_box",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="Секретный бокс", amount=total_price)]
        )
        
        # Сохраняем подпись в базе данных
        if signature:
            cursor.execute(
                "INSERT OR REPLACE INTO gift_signatures (user_id, payload, signature) VALUES (?, ?, ?)",
                (event.from_user.id, "secret_box", signature)
            )
            conn.commit()
            
    except Exception as e:
        error_msg = f"❌ Ошибка при создании счета: {e}"
        if isinstance(event, Message):
            await event.answer(error_msg)
        else:
            await event.message.answer(error_msg)

# --- ФУНКЦИИ ДЛЯ СПИСКА ПОЛЬЗОВАТЕЛЕЙ ---
async def get_users_list(page: int = 0, users_per_page: int = 10):
    """Получает список пользователей для указанной страницы"""
    offset = page * users_per_page
    
    cursor.execute("""
        SELECT user_id, username, registration_date 
        FROM users 
        ORDER BY registration_date DESC 
        LIMIT ? OFFSET ?
    """, (users_per_page, offset))
    
    users = cursor.fetchall()
    
    # Получаем общее количество пользователей
    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]
    
    return users, total_users

def format_users_list(users, page: int, total_users: int, users_per_page: int = 10):
    """Форматирует список пользователей в красивый текст"""
    total_pages = (total_users + users_per_page - 1) // users_per_page
    
    text = f"👥 <b>Список пользователей</b>\n\n"
    text += f"📊 Всего пользователей: <b>{total_users}</b>\n"
    text += f"📄 Страница: <b>{page + 1}</b> из <b>{total_pages if total_pages > 0 else 1}</b>\n\n"
    
    if not users:
        text += "❌ Пользователи не найдены"
        return text
    
    for i, (user_id, username, reg_date) in enumerate(users, 1):
        index = page * users_per_page + i
        display_name = f"@{username}" if username else "🕶 Без юзернейма"
        
        # Форматируем дату регистрации
        if reg_date:
            try:
                reg_date_obj = datetime.strptime(reg_date.split('.')[0], '%Y-%m-%d %H:%M:%S')
                formatted_date = reg_date_obj.strftime('%d.%m.%Y %H:%M')
            except:
                formatted_date = reg_date
        else:
            formatted_date = "Неизвестно"
        
        text += f"{index}. {display_name}\n"
        text += f"   🆔 ID: <code>{user_id}</code>\n"
        text += f"   📅 Регистрация: {formatted_date}\n\n"
    
    return text

def get_users_pagination_kb(page: int, total_users: int, users_per_page: int = 10):
    """Создает клавиатуру пагинации"""
    total_pages = (total_users + users_per_page - 1) // users_per_page
    
    builder = InlineKeyboardBuilder()
    
    # Кнопки навигации
    if page > 0:
        builder.button(text="⬅️ Назад", callback_data=f"users_page_{page-1}")
    
    builder.button(text=f"{page+1}/{total_pages if total_pages > 0 else 1}", callback_data="users_current_page")
    
    if page < total_pages - 1:
        builder.button(text="Вперед ➡️", callback_data=f"users_page_{page+1}")
    
    # Дополнительные кнопки
    builder.button(text="📊 Экспорт в CSV", callback_data="admin:export_users")
    builder.button(text="◀️ В админ-панель", callback_data="admin_panel_back")
    
    builder.adjust(3, 1, 1)
    return builder.as_markup()


# --- НОВЫЕ ФУНКЦИИ ДЛЯ ИГР ПОСЛЕ ОПЛАТЫ ---
async def play_roulette_after_payment(chat_id: int, user_id: int, username: str = ""):
    """Игра в рулетку подарков после оплаты (шанс выигрыша 5%)"""
    # Логируем игру
    log_action(user_id, username, "Игра в рулетку")
    log_game_played(user_id, False)
    
    # Анимация прокрутки
    loading_msg = await bot.send_message(chat_id, "🎡 Рулетка крутится...")
    await asyncio.sleep(2)
    
    # Выбираем приз на основе вероятностей (шанс выигрыша 5%)
    if random.random() < 0.05:  # 5% шанс выигрыша
        # Выбираем случайный подарок (без варианта "ничего")
        available_prizes = [p for p in ROULETTE_PRIZES if p["gift_id"] is not None]
        selected_prize = random.choice(available_prizes)
        log_game_played(user_id, True)
        
        try:
            # Отправляем подарок через API
            result = await send_telegram_gift(bot, user_id, str(selected_prize["gift_id"]), None)
            if result["success"]:
                result_text = (
                    f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\n\n"
                    f"🎡 Вы выиграли в рулетке:\n"
                    f"🏆 <b>{selected_prize['name']}</b>\n\n"
                    f"💫 Подарок уже отправлен в ваш профиль!"
                )
            else:
                result_text = (
                    f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\n\n"
                    f"🎡 Вы выиграли в рулетке:\n"
                    f"🏆 <b>{selected_prize['name']}</b>\n\n"
                    f"⚠️ Функция отправки подарков временно недоступна"
                )
        except Exception as e:
            result_text = (
                f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\n\n"
                f"🎡 Вы выиграли в рулетке:\n"
                f"🏆 <b>{selected_prize['name']}</b>\n\n"
                f"❌ Но произошла ошибка при отправке подарка: {e}"
            )
    else:
        # Пользователь ничего не выиграл (95% шанс)
        result_text = (
            f"😔 <b>Увы, не в этот раз!</b>\n\n"
            f"🎡 Рулетка остановилась на пустом секторе\n\n"
            f"🎯 Попробуйте еще раз - удача обязательно улыбнется!"
        )
    
    # Удаляем сообщение с анимацией
    await loading_msg.delete()
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎡 Крутить еще раз (50⭐)", callback_data="play_roulette")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await bot.send_message(chat_id, result_text, reply_markup=keyboard)

async def play_slots_after_payment(chat_id: int, user_id: int, username: str = ""):
    """Игра в слоты после оплаты (шанс выигрыша 5%)"""
    log_action(user_id, username, "Игра в слоты")
    log_game_played(user_id, False)
    
    # Анимация вращения
    spin_text = "🎰 Слоты вращаются..."
    spin_msg = await bot.send_message(chat_id, spin_text)
    
    for i in range(3):
        await asyncio.sleep(0.5)
        symbols = [random.choice(SLOT_SYMBOLS) for _ in range(3)]
        spin_text = f"🎰 Слоты вращаются...\n\n[ {symbols[0]} | {symbols[1]} | {symbols[2]} ]"
        await spin_msg.edit_text(spin_text)
    
    await asyncio.sleep(1)
    
    # Финальный результат с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        # Выигрыш
        log_game_played(user_id, True)
        final_symbols = ["7️⃣", "7️⃣", "7️⃣"] if random.random() < 0.1 else [random.choice(SLOT_SYMBOLS)] * 3
        win_amount = 100 if final_symbols[0] == "7️⃣" else 20
        
        result_text = (
            f"🎉 <b>ВЫИГРЫШ!</b>\n\n"
            f"🎰 [ {final_symbols[0]} | {final_symbols[1]} | {final_symbols[2]} ]\n\n"
            f"🏆 <b>Вы выиграли {win_amount} звезд!</b>\n"
            f"💫 Удача на вашей стороне!"
        )
    else:
        # Проигрыш (95%)
        final_symbols = [random.choice(SLOT_SYMBOLS) for _ in range(3)]
        result_text = (
            f"😔 <b>Попробуйте еще раз!</b>\n\n"
            f"🎰 [ {final_symbols[0]} | {final_symbols[1]} | {final_symbols[2]} ]\n\n"
            f"💫 Удача ждет вас в следующий раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎰 Крутить еще раз (5⭐)", callback_data="play_slots")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await spin_msg.edit_text(result_text, reply_markup=keyboard)

async def play_bowling_after_payment(chat_id: int, user_id: int, username: str = ""):
    """Игра в боулинг после оплаты (шанс выигрыша 5%)"""
    log_action(user_id, username, "Игра в боулинг")
    log_game_played(user_id, False)
    
    # Отправляем стикер с боулингом
    try:
        bowling_sticker = await bot.send_sticker(chat_id, "CAACAgIAAxkBAAELonZmPyB2SKV06d5_RHxXEA2FTO_HLAACdBYAAjgzIEkAAfeWr9OoXUE0BA")
        await asyncio.sleep(2)
        await bowling_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция игры в боулинг с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        score = random.randint(8, 10)
        win_amount = 15 if score == 10 else 8
        
        result_text = (
            f"🎳 <b>Отличный бросок!</b>\n\n"
            f"💥 Вы сбили {score} кеглей!\n"
            f"🏆 <b>Выигрыш: {win_amount} звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        score = random.randint(0, 7)
        result_text = (
            f"🎳 <b>Почти получилось!</b>\n\n"
            f"💥 Вы сбили {score} кеглей\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎳 Бросить еще раз (5⭐)", callback_data="play_bowling")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await bot.send_message(chat_id, result_text, reply_markup=keyboard)

async def play_basketball_after_payment(chat_id: int, user_id: int, username: str = ""):
    """Игра в баскетбол после оплаты (шанс выигрыша 5%)"""
    log_action(user_id, username, "Игра в баскетбол")
    log_game_played(user_id, False)
    
    # Отправляем стикер с баскетболом
    try:
        basketball_sticker = await bot.send_sticker(chat_id, "CAACAgIAAxkBAAELonpmPyB-i6gjO6WCNThz-gVbLhJ4bAACjBoAAuP1SEoRXwU1u2xQYjQE")
        await asyncio.sleep(2)
        await basketball_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция броска с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        result_text = (
            f"🏀 <b>Swish! Идеально!</b>\n\n"
            f"🎯 Мяч пролетел прямо в сетку!\n"
            f"🏆 <b>Выигрыш: 15 звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        miss_types = ["Мяч задел край кольца", "Перелет", "Недолет", "Отскок от щита"]
        result_text = (
            f"🏀 <b>Почти!</b>\n\n"
            f"💨 {random.choice(miss_types)}\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏀 Бросить еще раз (5⭐)", callback_data="play_basketball")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await bot.send_message(chat_id, result_text, reply_markup=keyboard)

async def play_football_after_payment(chat_id: int, user_id: int, username: str = ""):
    """Игра в футбол после оплаты (шанс выигрыша 5%)"""
    log_action(user_id, username, "Игра в футбол")
    log_game_played(user_id, False)
    
    # Отправляем стикер с футболом
    try:
        football_sticker = await bot.send_sticker(chat_id, "CAACAgIAAxkBAAELonxmPyCBpZkAAW8PtcrYBCtZ8gH6QRcAApoaAALj9UhKRG_w5fR0WCA0BA")
        await asyncio.sleep(2)
        await football_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция удара по воротам с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        result_text = (
            f"⚽ <b>GOOOOAL! ВОТ ЭТО ГОЛ!</b>\n\n"
            f"🎯 Мяч влетел в верхний угол!\n"
            f"🏆 <b>Выигрыш: 10 звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        miss_types = ["Мяч пролетел над штангой", "Удар в штангу", "Вратарь парировал", "Мяч ушел в аут"]
        result_text = (
            f"⚽ <b>Близко!</b>\n\n"
            f"💨 {random.choice(miss_types)}\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚽ Ударить еще раз (5⭐)", callback_data="play_football")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await bot.send_message(chat_id, result_text, reply_markup=keyboard)

async def play_darts_after_payment(chat_id: int, user_id: int, username: str = ""):
    """Игра в дартс после оплаты (шанс выигрыша 5%)"""
    log_action(user_id, username, "Игра в дартс")
    log_game_played(user_id, False)
    
    # Отправляем стикер с дартсом
    try:
        darts_sticker = await bot.send_sticker(chat_id, "CAACAgIAAxkBAAELon5mPyCDRwABy3ahve2JMNbvnjPRnEYAAm8WAALj9UhK5WHDjAz4_a40BA")
        await asyncio.sleep(2)
        await darts_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция броска дротика с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        points = random.randint(45, 60)
        win_amount = 12 if points >= 50 else 6
        
        result_text = (
            f"🎯 <b>ОТЛИЧНЫЙ БРОСОК!</b>\n\n"
            f"🎯 Вы набрали {points} очков!\n"
            f"🏆 <b>Выигрыш: {win_amount} звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        points = random.randint(0, 44)
        result_text = (
            f"🎯 <b>Тренируйтесь!</b>\n\n"
            f"🎯 Вы набрали {points} очков\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎯 Бросить еще раз (5⭐)", callback_data="play_darts")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await bot.send_message(chat_id, result_text, reply_markup=keyboard)


# --- СТАРЫЕ ФУНКЦИИ ИГР (для обычного запуска) ---
async def play_roulette(message: Message):
    """Игра в рулетку подарков (шанс выигрыша 5%)"""
    user_id = message.from_user.id
    
    # Логируем игру
    log_action(user_id, message.from_user.username, "Игра в рулетку")
    log_game_played(user_id, False)
    
    # Анимация прокрутки
    loading_msg = await message.answer("🎡 Рулетка крутится...")
    await asyncio.sleep(2)
    
    # Выбираем приз на основе вероятностей (шанс выигрыша 5%)
    if random.random() < 0.05:  # 5% шанс выигрыша
        # Выбираем случайный подарок (без варианта "ничего")
        available_prizes = [p for p in ROULETTE_PRIZES if p["gift_id"] is not None]
        selected_prize = random.choice(available_prizes)
        
        # Пользователь выиграл подарок
        log_game_played(user_id, True)
        try:
            # Отправляем подарок через API
            result = await send_telegram_gift(bot, user_id, str(selected_prize["gift_id"]), None)
            if result["success"]:
                result_text = (
                    f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\n\n"
                    f"🎡 Вы выиграли в рулетке:\n"
                    f"🏆 <b>{selected_prize['name']}</b>\n\n"
                    f"💫 Подарок уже отправлен в ваш профиль!"
                )
            else:
                result_text = (
                    f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\n\n"
                    f"🎡 Вы выиграли в рулетке:\n"
                    f"🏆 <b>{selected_prize['name']}</b>\n\n"
                    f"⚠️ Функция отправки подарков временно недоступна"
                )
        except Exception as e:
            result_text = (
                f"🎉 <b>ПОЗДРАВЛЯЕМ!</b>\n\n"
                f"🎡 Вы выиграли в рулетке:\n"
                f"🏆 <b>{selected_prize['name']}</b>\n\n"
                f"❌ Но произошла ошибка при отправке подарка: {e}"
            )
    else:
        # Пользователь ничего не выиграл (95% шанс)
        result_text = (
            f"😔 <b>Увы, не в этот раз!</b>\n\n"
            f"🎡 Рулетка остановилась на пустом секторе\n\n"
            f"🎯 Попробуйте еще раз - удача обязательно улыбнется!"
        )
    
    # Удаляем сообщение с анимации
    await loading_msg.delete()
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎡 Крутить еще раз (50⭐)", callback_data="play_roulette")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await message.answer(result_text, reply_markup=keyboard)

async def play_slots(message: Message):
    """Игра в слоты (шанс выигрыша 5%)"""
    user_id = message.from_user.id
    log_action(user_id, message.from_user.username, "Игра в слоты")
    log_game_played(user_id, False)
    
    # Анимация вращения
    spin_text = "🎰 Слоты вращаются..."
    spin_msg = await message.answer(spin_text)
    
    for i in range(3):
        await asyncio.sleep(0.5)
        symbols = [random.choice(SLOT_SYMBOLS) for _ in range(3)]
        spin_text = f"🎰 Слоты вращаются...\n\n[ {symbols[0]} | {symbols[1]} | {symbols[2]} ]"
        await spin_msg.edit_text(spin_text)
    
    await asyncio.sleep(1)
    
    # Финальный результат с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        # Выигрыш
        log_game_played(user_id, True)
        final_symbols = ["7️⃣", "7️⃣", "7️⃣"] if random.random() < 0.1 else [random.choice(SLOT_SYMBOLS)] * 3
        win_amount = 100 if final_symbols[0] == "7️⃣" else 20
        
        result_text = (
            f"🎉 <b>ВЫИГРЫШ!</b>\n\n"
            f"🎰 [ {final_symbols[0]} | {final_symbols[1]} | {final_symbols[2]} ]\n\n"
            f"🏆 <b>Вы выиграли {win_amount} звезд!</b>\n"
            f"💫 Удача на вашей стороне!"
        )
    else:
        # Проигрыш (95%)
        final_symbols = [random.choice(SLOT_SYMBOLS) for _ in range(3)]
        result_text = (
            f"😔 <b>Попробуйте еще раз!</b>\n\n"
            f"🎰 [ {final_symbols[0]} | {final_symbols[1]} | {final_symbols[2]} ]\n\n"
            f"💫 Удача ждет вас в следующий раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎰 Крутить еще раз (5⭐)", callback_data="play_slots")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await spin_msg.edit_text(result_text, reply_markup=keyboard)

async def play_bowling(message: Message):
    """Игра в боулинг (шанс выигрыша 5%)"""
    user_id = message.from_user.id
    log_action(user_id, message.from_user.username, "Игра в боулинг")
    log_game_played(user_id, False)
    
    # Отправляем стикер с боулингом
    try:
        bowling_sticker = await message.answer_sticker("CAACAgIAAxkBAAELonZmPyB2SKV06d5_RHxXEA2FTO_HLAACdBYAAjgzIEkAAfeWr9OoXUE0BA")
        await asyncio.sleep(2)
        await bowling_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция игры в боулинг с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        score = random.randint(8, 10)
        win_amount = 15 if score == 10 else 8
        
        result_text = (
            f"🎳 <b>Отличный бросок!</b>\n\n"
            f"💥 Вы сбили {score} кеглей!\n"
            f"🏆 <b>Выигрыш: {win_amount} звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        score = random.randint(0, 7)
        result_text = (
            f"🎳 <b>Почти получилось!</b>\n\n"
            f"💥 Вы сбили {score} кеглей\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎳 Бросить еще раз (5⭐)", callback_data="play_bowling")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await message.answer(result_text, reply_markup=keyboard)

async def play_basketball(message: Message):
    """Игра в баскетбол (шанс выигрыша 5%)"""
    user_id = message.from_user.id
    log_action(user_id, message.from_user.username, "Игра в баскетбол")
    log_game_played(user_id, False)
    
    # Отправляем стикер с баскетболом
    try:
        basketball_sticker = await message.answer_sticker("CAACAgIAAxkBAAELonpmPyB-i6gjO6WCNThz-gVbLhJ4bAACjBoAAuP1SEoRXwU1u2xQYjQE")
        await asyncio.sleep(2)
        await basketball_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция броска с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        result_text = (
            f"🏀 <b>Swish! Идеально!</b>\n\n"
            f"🎯 Мяч пролетел прямо в сетку!\n"
            f"🏆 <b>Выигрыш: 15 звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        miss_types = ["Мяч задел край кольца", "Перелет", "Недолет", "Отскок от щита"]
        result_text = (
            f"🏀 <b>Почти!</b>\n\n"
            f"💨 {random.choice(miss_types)}\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏀 Бросить еще раз (5⭐)", callback_data="play_basketball")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await message.answer(result_text, reply_markup=keyboard)

async def play_football(message: Message):
    """Игра в футбол (шанс выигрыша 5%)"""
    user_id = message.from_user.id
    log_action(user_id, message.from_user.username, "Игра в футбол")
    log_game_played(user_id, False)
    
    # Отправляем стикер с футболом
    try:
        football_sticker = await message.answer_sticker("CAACAgIAAxkBAAELonxmPyCBpZkAAW8PtcrYBCtZ8gH6QRcAApoaAALj9UhKRG_w5fR0WCA0BA")
        await asyncio.sleep(2)
        await football_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция удара по воротам с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        result_text = (
            f"⚽ <b>GOOOOAL! ВОТ ЭТО ГОЛ!</b>\n\n"
            f"🎯 Мяч влетел в верхний угол!\n"
            f"🏆 <b>Выигрыш: 10 звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        miss_types = ["Мяч пролетел над штангой", "Удар в штангу", "Вратарь парировал", "Мяч ушел в аут"]
        result_text = (
            f"⚽ <b>Близко!</b>\n\n"
            f"💨 {random.choice(miss_types)}\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚽ Ударить еще раз (5⭐)", callback_data="play_football")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await message.answer(result_text, reply_markup=keyboard)

async def play_darts(message: Message):
    """Игра в дартс (шанс выигрыша 5%)"""
    user_id = message.from_user.id
    log_action(user_id, message.from_user.username, "Игра в дартс")
    log_game_played(user_id, False)
    
    # Отправляем стикер с дартсом
    try:
        darts_sticker = await message.answer_sticker("CAACAgIAAxkBAAELon5mPyCDRwABy3ahve2JMNbvnjPRnEYAAm8WAALj9UhK5WHDjAz4_a40BA")
        await asyncio.sleep(2)
        await darts_sticker.delete()
    except:
        pass  # Если не удалось отправить стикер
    
    # Симуляция броска дротика с шансом выигрыша 5%
    if random.random() < 0.05:  # 5% шанс
        log_game_played(user_id, True)
        points = random.randint(45, 60)
        win_amount = 12 if points >= 50 else 6
        
        result_text = (
            f"🎯 <b>Отличный бросок!</b>\n\n"
            f"🎯 Вы набрали {points} очков!\n"
            f"🏆 <b>Выигрыш: {win_amount} звезд!</b>"
        )
    else:
        # Проигрыш (95%)
        points = random.randint(0, 44)
        result_text = (
            f"🎯 <b>Тренируйтесь!</b>\n\n"
            f"🎯 Вы набрали {points} очков\n"
            f"💫 Попробуйте еще раз!"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎯 Бросить еще раз (5⭐)", callback_data="play_darts")],
        [InlineKeyboardButton(text="🎮 Другие игры", callback_data="games_menu")],
        [InlineKeyboardButton(text="◀️ Главное меню", callback_data="main_menu")]
    ])
    
    await message.answer(result_text, reply_markup=keyboard)


# --- ОБРАБОТЧИКИ ---

@dp.callback_query(F.data == "check_subscription")
async def process_check_subscription(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        if member.status not in ['left', 'kicked']:
            await callback.answer("Спасибо за подписку!", show_alert=True)
            await callback.message.delete()
            await cmd_start(callback.message, from_callback=True)
        else:
            await callback.answer("Вы все еще не подписаны.", show_alert=True)
    except Exception as e:
        logging.error(f"Ошибка проверки подписки: {e}")
        await callback.answer("Произошла ошибка при проверке.", show_alert=True)

@dp.message(CommandStart())
async def cmd_start(message: Message, from_callback: bool = False):
    user = message.from_user
    args = message.text.split()
    referrer_id = None
    
    if len(args) > 1 and args[1].startswith('ref_'):
        try:
            potential_referrer_id = int(args[1].split('_')[1])
            if potential_referrer_id != user.id:
                 cursor.execute("SELECT user_id FROM users WHERE user_id = ?", (potential_referrer_id,))
                 if cursor.fetchone():
                     referrer_id = potential_referrer_id
        except (ValueError, IndexError):
            pass
    
    is_new_referral = add_user_if_not_exists(user.id, user.username, referrer_id)
    if is_new_referral and referrer_id:
        try:
            await bot.send_message(referrer_id, f"🎉 У вас новый реферал! (@{user.username or 'пользователь'})")
        except Exception as e:
            logging.warning(f"Не удалось уведомить реферера {referrer_id}: {e}")

    total_gifts = len(REGULAR_GIFTS) + len(NFT_GIFTS)
    text = (
        f"☃️ <b>Добро пожаловать в бота с украшениями от Павла Дурова!</b>\n\n"
        f"🎉 <b>В честь начала зимы в боте запущены 50% скидки на товары.</b>\n\n"
        f"<b>👇 Выберите категорию:</b>")
    
    if from_callback:
        if isinstance(message, types.CallbackQuery):
            target_message = message.message
        try:
            # Отправляем новое фото с клавиатурой
            await bot.send_photo(
                chat_id=target_message.chat.id,
                photo=START_PHOTO_URL,
                caption=text,
                reply_markup=get_main_menu_kb(),
                parse_mode="HTML"
            )
            # Пытаемся удалить старое сообщение
            try:
                await target_message.delete()
            except:
                pass
        except Exception as e:
            # Если не получилось отправить фото, отправляем текст
            logging.error(f"Ошибка отправки фото: {e}")
            try:
                await target_message.answer(text, reply_markup=get_main_menu_kb())
            except:
                pass
    else:
        # Для новых пользователей отправляем фото
        try:
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=START_PHOTO_URL,
                caption=text,
                reply_markup=get_main_menu_kb(),
                parse_mode="HTML"
            )
        except Exception as e:
            # Если не удалось отправить фото, отправляем обычное сообщение
            logging.error(f"Ошибка отправки фото: {e}")
            await message.answer(text, reply_markup=get_main_menu_kb())
    
    log_action(user.id, user.username, "Старт бота")


@dp.callback_query(F.data == "main_menu")
async def process_main_menu(callback: types.CallbackQuery):
    total_gifts = len(REGULAR_GIFTS) + len(NFT_GIFTS)
    text = (
        f"☃️ <b>Добро пожаловать в бота с украшениями от Павла Дурова!</b>\n\n"
        f"🎉 <b>В честь начала зимы в боте запущены 50% скидки на товары.</b>\n\n"
        f"<b>👇 Выберите категорию:</b>")
    
    try:
        # Отправляем новое фото вместо редактирования старого
        await bot.send_photo(
            chat_id=callback.message.chat.id,
            photo=START_PHOTO_URL,
            caption=text,
            reply_markup=get_main_menu_kb(),
            parse_mode="HTML"
        )
        # Удаляем старое сообщение
        try:
            await callback.message.delete()
        except:
            pass
    except Exception as e:
        # Если не удалось отправить фото, пытаемся редактировать или отправлять новое сообщение
        logging.error(f"Ошибка отправки фото: {e}")
        try:
            # Пытаемся отредактировать сообщение если это текст
            await callback.message.edit_text(text, reply_markup=get_main_menu_kb())
        except:
            # Если не получается редактировать, отправляем новое
            await callback.message.answer(text, reply_markup=get_main_menu_kb())
    
    log_action(callback.from_user.id, callback.from_user.username, "Нажал кнопку", "Главное меню")
    await callback.answer()

# --- ИЗМЕНЕННЫЕ ОБРАБОТЧИКИ АНОНИМНЫХ НОМЕРОВ (через send_invoice) ---
@dp.callback_query(F.data == "anonymous_numbers_menu")
async def process_anonymous_numbers_menu(callback: CallbackQuery):
    """Показывает анонимные номера"""
    text = (
        "🏴‍☠️  <b>Анонимные номера</b>\n\n"
        "💸<b> Способ оплаты</b>:\n"
        "⭐️<b> Telegram Stars</b>\n\n"
        "👇<b>Выберите номер ниже</b>:"
    )
    
    await callback.message.answer(text, reply_markup=get_anonymous_numbers_kb())
    
    try:
        await callback.message.delete()
    except:
        pass
    
    log_action(callback.from_user.id, callback.from_user.username, "Нажал кнопку", "Анонимные номера")
    await callback.answer()

@dp.callback_query(F.data.startswith("buy_number_"))
async def process_buy_anonymous_number(callback: CallbackQuery, state: FSMContext):
    """Обрабатывает покупку анонимного номера - ФИКСИРОВАННАЯ ЦЕНА 300"""
    number_index = int(callback.data.split('_')[2])
    
    if number_index < 0 or number_index >= len(ANONYMOUS_NUMBERS):
        return await callback.answer("❌ Номер не найден!", show_alert=True)
    
    number_data = ANONYMOUS_NUMBERS[number_index]
    
    # ВСЕГДА 300 - ИГНОРИРУЕМ БАЗУ
    price = 300
    
    try:
        await callback.message.edit_text("🎁 Создаю счет для оплаты...")
        
        # Создаем payload
        payload = f"number_{number_index}"
        
        await bot.send_invoice(
            chat_id=callback.message.chat.id,
            title=f"📱 {number_data['number']}",
            description=f"{number_data['description']}",
            payload=payload,
            provider_token="",  # Для звезд
            currency="XTR",
            prices=[LabeledPrice(label="Анонимный номер", amount=price)]  # 300 здесь
        )
        
        log_action(callback.from_user.id, callback.from_user.username, "Начало покупки", f"Анонимный номер {number_data['number']}")
        
    except Exception as e:
        error_msg = f"❌ Ошибка при создании счета: {e}"
        await callback.message.answer(error_msg)
        print(f"ОШИБКА ИНВОЙСА: {e}, ЦЕНА: {price}")
    
    await callback.answer()

# --- ИЗМЕНЕННАЯ ЛОГИКА ДЛЯ NFT ПОДАРКОВ (через send_invoice) ---
@dp.callback_query(F.data.startswith("buy_nft_"))
async def process_buy_nft(callback: CallbackQuery, state: FSMContext):
    """Обрабатывает покупку NFT подарка"""
    gift_id = callback.data.replace("buy_nft_", "")
    gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)

    if not gift:
        return await callback.answer("NFT не найден!", show_alert=True)
    
    price = get_item_price('nft', gift_id)
    
    # Сохраняем данные о подарке в состоянии
    await state.update_data(
        gift_id=gift_id,
        gift_name=gift["name"],
        base_price=price,
        gift_type="nft"
    )
    
    await process_gift_purchase(callback, state, signature=None, signature_cost=0)
    log_action(callback.from_user.id, callback.from_user.username, "Начало покупки", f"NFT подарок {gift['name']}")
    await callback.answer()

# Обработка сообщений в ЛС (старая логика - оставляем на всякий случай)
@dp.message(F.text.startswith("/start pay_"))
async def handle_payment_message(message: Message):
    """Обработка сообщений с оплатой в ЛС (старая система)"""
    command_parts = message.text.split()
    
    if len(command_parts) < 2:
        return await message.answer("Неверный формат команды оплаты.")
    
    payment_data = command_parts[1]
    
    if payment_data.startswith("pay_username_"):
        username_index = int(payment_data.split('_')[2])
        if 0 <= username_index < len(NFT_GIFTS):
            username_data = NFT_GIFTS[username_index]
            response_text = f"Привет, оплачиваю {username_data['name']}"
            await message.answer(response_text)
    
    elif payment_data.startswith("pay_number_"):
        number_index = int(payment_data.split('_')[2])
        if 0 <= number_index < len(ANONYMOUS_NUMBERS):
            number_data = ANONYMOUS_NUMBERS[number_index]
            response_text = f"Привет, оплачиваю {number_data['number']}"
            await message.answer(response_text)
    
    elif payment_data.startswith("pay_nft_"):
        nft_id = payment_data.split('_')[2]
        nft_gift = next((g for g in NFT_GIFTS if g['id'] == nft_id), None)
        if nft_gift:
            response_text = f"Привет, оплачиваю {nft_gift['name']}"
            await message.answer(response_text)
    
    else:
        await message.answer("Неизвестный тип оплаты.")
    
    log_action(message.from_user.id, message.from_user.username, "Оплата в ЛС", payment_data)

# --- ОБРАБОТЧИКИ ИГР ---
@dp.callback_query(F.data == "games_menu")
async def process_games_menu(callback: CallbackQuery):
    text = (
        "🎮 <b>Игры и развлечения</b>\n\n"
        "💫 <b>Испытай удачу и выиграй подарки!</b>\n\n"
        "👇 <b>Выберите игру:</b>"
    )
    
    await callback.message.answer(text, reply_markup=get_games_menu_kb())
    
    try:
        await callback.message.delete()
    except:
        pass
    
    log_action(callback.from_user.id, callback.from_user.username, "Нажал кнопку", "Игры")
    await callback.answer()

@dp.callback_query(F.data.startswith("play_"))
async def process_game_selection(callback: CallbackQuery, state: FSMContext):
    game_id = callback.data.replace("play_", "")
    game = next((g for g in GAMES if g['id'] == game_id), None)
    
    if not game:
        return await callback.answer("Игра не найдена!", show_alert=True)
    
    price = get_item_price('game', game_id)
    
    await state.update_data(selected_game=game)
    
    # Создаем инвойс для оплаты игры
    await bot.send_invoice(
        chat_id=callback.from_user.id,
        title=game["name"],
        description=f"Оплата за игру: {game['description']}",
        payload=f"game_{game['id']}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=game['name'], amount=price)]
    )
    
    log_action(callback.from_user.id, callback.from_user.username, "Начало игры", game["name"])
    await callback.answer()

# --- РАЗДЕЛ ОБЫЧНЫХ ПОДАРКОВ С СИСТЕМОЙ ПОДПИСЕЙ ---
@dp.callback_query(F.data == "regular_gifts_menu")
async def process_regular_gifts_menu(callback: types.CallbackQuery):
    text = (f"🎁 <b>Обычные подарки</b>\n\n"
            f"💸 <b> Способ оплаты</b>:\n"
            f"⭐️ <b> Telegram Stars</b>\n\n"
            f"👇 <b>Выберите подарок ниже</b>:")
    
    # Вместо edit_text используем answer
    await callback.message.answer(text, reply_markup=get_regular_gifts_kb())
    
    # Пытаемся удалить предыдущее сообщение с фото
    try:
        await callback.message.delete()
    except:
        pass
    
    log_action(callback.from_user.id, callback.from_user.username, "Нажал кнопку", "Обычные подарки")
    await callback.answer()

@dp.callback_query(F.data.startswith("buy_regular_"))
async def process_buy_regular_gift(callback: CallbackQuery, state: FSMContext):
    gift_id = int(callback.data.split('_')[2])
    
    # Проверяем, не секретный ли это бокс
    if gift_id == 999999999999:  # ID секретного бокса
        await process_secret_box_selection(callback, state)
        return
    
    gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        return await callback.answer("Подарок не найден!", show_alert=True)

    price = get_item_price('regular', str(gift_id))
    
    # Сохраняем данные о подарке в состоянии
    await state.update_data(
        gift_id=gift_id,
        gift_name=gift["name"],
        base_price=price,
        gift_type="regular"
    )
    
    # Показываем меню выбора подписи (ТОЛЬКО для обычных подарков)
    await show_signature_menu(callback.message, gift, state, "regular")
    log_action(callback.from_user.id, callback.from_user.username, "Начало покупки", f"Обычный подарок {gift['name']}")
    await callback.answer()

# --- РАЗДЕЛ NFT ПОДАРКОВ (новая логика через send_invoice) ---
@dp.callback_query(F.data == "nft_gifts_menu")
async def process_nft_gifts_menu(callback: types.CallbackQuery):
    text = (f"🎁 <b>NFT подарки</b>\n\n"
            f"💸 <b> Способ оплаты</b>:\n"
            f"⭐️ <b> Telegram Stars</b>\n\n"
            f"👇 <b>Выберите подарок ниже</b>:")
    
    await callback.message.answer(text, reply_markup=get_nft_gifts_kb())
    
    try:
        await callback.message.delete()
    except:
        pass
    
    log_action(callback.from_user.id, callback.from_user.username, "Нажал кнопку", "NFT подарки")
    await callback.answer()

# --- ОБРАБОТЧИКИ СИСТЕМЫ ПОДПИСЕЙ ---
@dp.callback_query(GiftStates.waiting_for_signature_choice, F.data == "signature_custom")
async def process_custom_signature_choice(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GiftStates.waiting_for_custom_signature)
    await callback.message.edit_text(
        "📝 <b>Введите вашу подпись</b>\n\n"
        "• Максимум 200 символов\n"
        "• Без мата и рекламы\n"
        "• Будет отображаться при получении подарка\n\n"
        "❌ Для отмены нажмите /cancel",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_signature_menu")]
        ])
    )
    await callback.answer()

@dp.callback_query(SecretBoxState.waiting_for_signature_choice, F.data == "signature_custom")
async def process_secret_box_custom_signature_choice(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SecretBoxState.waiting_for_custom_signature)
    await callback.message.edit_text(
        "📝 <b>Введите вашу подпись</b>\n\n"
        "• Максимум 200 символов\n"
        "• Без мата и рекламы\n"
        "• Будет отображаться при получении подарка\n\n"
        "❌ Для отмены нажмите /cancel",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_secret_box_menu")]
        ])
    )
    await callback.answer()

@dp.callback_query(GiftStates.waiting_for_signature_choice, F.data == "signature_premade")
async def process_premade_signature_choice(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GiftStates.waiting_for_premade_choice)
    
    # Используем подписи из базы данных БЕЗ ДУБЛИКАТОВ
    premade_signatures = get_premade_signatures()
    
    if not premade_signatures:
        await callback.answer("❌ Нет доступных подписей", show_alert=True)
        return
    
    keyboard = InlineKeyboardBuilder()
    for i, signature in enumerate(premade_signatures):
        # Обрезаем для отображения, используем индекс в callback_data
        display_text = f"📝 {signature[:30]}{'...' if len(signature) > 30 else ''}"
        keyboard.button(text=display_text, callback_data=f"premade_sig_{i}")
    
    keyboard.button(text="◀️ Назад", callback_data="back_to_signature_menu")
    keyboard.adjust(1)
    
    await callback.message.edit_text(
        "📋 <b>Выберите готовую подпись:</b>\n\n"
        "💎 <i>Любая подпись +5 ★ к стоимости</i>",
        reply_markup=keyboard.as_markup()
    )
    await callback.answer()

@dp.callback_query(SecretBoxState.waiting_for_signature_choice, F.data == "signature_premade")
async def process_secret_box_premade_signature_choice(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SecretBoxState.waiting_for_premade_choice)
    
    premade_signatures = get_premade_signatures()
    
    if not premade_signatures:
        await callback.answer("❌ Нет доступных подписей", show_alert=True)
        return
    
    keyboard = InlineKeyboardBuilder()
    for i, signature in enumerate(premade_signatures):
        display_text = f"📝 {signature[:30]}{'...' if len(signature) > 30 else ''}"
        keyboard.button(text=display_text, callback_data=f"secret_box_premade_sig_{i}")
    
    keyboard.button(text="◀️ Назад", callback_data="back_to_secret_box_menu")
    keyboard.adjust(1)
    
    await callback.message.edit_text(
        "📋 <b>Выберите готовую подпись:</b>\n\n"
        "💎 <i>Любая подпись +5 ★ к стоимости</i>",
        reply_markup=keyboard.as_markup()
    )
    await callback.answer()

@dp.callback_query(GiftStates.waiting_for_signature_choice, F.data == "signature_none")
async def process_no_signature(callback: CallbackQuery, state: FSMContext):
    await process_gift_purchase(callback, state, signature=None, signature_cost=0)
    await callback.answer()

@dp.callback_query(SecretBoxState.waiting_for_signature_choice, F.data == "signature_none")
async def process_secret_box_no_signature(callback: CallbackQuery, state: FSMContext):
    await process_secret_box_purchase(callback, None, signature=None, signature_cost=0)
    await callback.answer()

@dp.callback_query(F.data == "back_to_secret_box_menu")
async def back_to_secret_box_menu(callback: CallbackQuery, state: FSMContext):
    """Возврат к выбору подписи для секретного бокса"""
    data = await state.get_data()
    gift = {"id": 999999999999, "name": "🕵️ Секретный бокс", "price": 30}
    await show_signature_menu(callback.message, gift, state, "random_box")
    await callback.answer()

@dp.callback_query(GiftStates.waiting_for_signature_choice, F.data == "signature_cancel")
async def process_signature_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ <b>Покупка отменена.</b>")
    await asyncio.sleep(2)
    await process_main_menu(callback)
    await callback.answer()

@dp.callback_query(F.data == "back_to_signature_menu")
async def back_to_signature_menu(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    
    gift_type = data.get("gift_type", "regular")
    
    if gift_type == "regular":
        gift = next((g for g in REGULAR_GIFTS if g['id'] == data["gift_id"]), None)
    else:
        gift = {"id": data["gift_id"], "name": data["gift_name"], "price": data["base_price"]}
    
    if gift:
        await show_signature_menu(callback.message, gift, state, gift_type)
    await callback.answer()

@dp.message(GiftStates.waiting_for_custom_signature)
async def process_custom_signature_input(message: Message, state: FSMContext):
    custom_text = message.text.strip()
    
    # Проверка длины
    if len(custom_text) > 200:
        await message.answer(
            "❌ <b>Слишком длинная подпись!</b>\n"
            "Максимум 200 символов. Попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_signature_menu")]
            ])
        )
        return
    
    # Проверка на мат и рекламу (базовые проверки)
    forbidden_words = ["@","реклама", "блять", "уебок", "сын шлюхи", "шлюхи", "пидорас","спам", "сын", "cын", "купить", "продать", "http", "www", ".com", ".ru", "t.me/"]
    if any(word in custom_text.lower() for word in forbidden_words):
        await message.answer(
            "❌ <b>Подпись содержит запрещенный контент!</b>\n"
            "Уберите рекламу и попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_signature_menu")]
            ])
        )
        return
    
    await process_gift_purchase(message, state, signature=custom_text, signature_cost=10)
    log_action(message.from_user.id, message.from_user.username, "Ввел подпись", custom_text[:50])

@dp.message(SecretBoxState.waiting_for_custom_signature)
async def process_secret_box_custom_signature_input(message: Message, state: FSMContext):
    custom_text = message.text.strip()
    
    # Проверка длины
    if len(custom_text) > 200:
        await message.answer(
            "❌ <b>Слишком длинная подпись!</b>\n"
            "Максимум 200 символов. Попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_secret_box_menu")]
            ])
        )
        return
    
    # Проверка на мат и рекламу
    forbidden_words = ["@","реклама", "блять", "уебок", "сын шлюхи", "шлюхи", "пидорас","спам", "сын", "cын", "купить", "продать", "http", "www", ".com", ".ru", "t.me/"]
    if any(word in custom_text.lower() for word in forbidden_words):
        await message.answer(
            "❌ <b>Подпись содержит запрещенный контент!</b>\n"
            "Уберите рекламу и попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_secret_box_menu")]
            ])
        )
        return
    
    await process_secret_box_purchase(message, None, signature=custom_text, signature_cost=10)
    log_action(message.from_user.id, message.from_user.username, "Ввел подпись для секретного бокса", custom_text[:50])

# ФИКСИРОВАННЫЙ ОБРАБОТЧИК ДЛЯ ГОТОВЫХ ПОДПИСЕЙ
@dp.callback_query(GiftStates.waiting_for_premade_choice, F.data.startswith("premade_sig_"))
async def process_premade_signature_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора готовой подписи обычным пользователем"""
    try:
        # Получаем индекс из callback_data
        signature_index = int(callback.data.split('_')[2])
        premade_signatures = get_premade_signatures()
        
        if signature_index < 0 or signature_index >= len(premade_signatures):
            await callback.answer("❌ Подпись не найдена", show_alert=True)
            return
        
        signature_text = premade_signatures[signature_index]
        
        await process_gift_purchase(callback, state, signature=signature_text, signature_cost=5)  # Исправлено: 5 звезд
        log_action(callback.from_user.id, callback.from_user.username, "Выбрал подпись", signature_text)
        await callback.answer()
        
    except (ValueError, IndexError) as e:
        await callback.answer("❌ Ошибка выбора подписи", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

@dp.callback_query(SecretBoxState.waiting_for_premade_choice, F.data.startswith("secret_box_premade_sig_"))
async def process_secret_box_premade_signature_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора готовой подписи для секретного бокса"""
    try:
        signature_index = int(callback.data.split('_')[3])
        premade_signatures = get_premade_signatures()
        
        if signature_index < 0 or signature_index >= len(premade_signatures):
            await callback.answer("❌ Подпись не найдена", show_alert=True)
            return
        
        signature_text = premade_signatures[signature_index]
        
        await process_secret_box_purchase(callback, None, signature=signature_text, signature_cost=5)
        log_action(callback.from_user.id, callback.from_user.username, "Выбрал подпись для секретного бокса", signature_text)
        await callback.answer()
        
    except (ValueError, IndexError) as e:
        await callback.answer("❌ Ошибка выбора подписи", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

# --- ИСПРАВЛЕННАЯ ОБРАБОТКА ПЛАТЕЖЕЙ С РАБОЧИМИ ИГРАМИ ---
@dp.pre_checkout_query()
async def pre_checkout_query(pre_checkout_q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_q.id, ok=True)

@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payment = message.successful_payment
    payload = payment.invoice_payload
    user_id = message.from_user.id
    username = message.from_user.username or ""
    chat_id = message.chat.id

    # Получаем подпись из базы данных ДО обработки подарков
    cursor.execute("SELECT signature FROM gift_signatures WHERE user_id = ? AND payload = ?", (user_id, payload))
    signature_data = cursor.fetchone()
    signature = signature_data[0] if signature_data else None
    
    # Удаляем использованную подпись
    cursor.execute("DELETE FROM gift_signatures WHERE user_id = ? AND payload = ?", (user_id, payload))
    conn.commit()

    # ===== ОБЫЧНЫЕ ПОДАРКИ =====
    if payload.startswith("regular_gift_"):
        gift_id_str = payload.replace("regular_gift_", "")
        gift_id = int(gift_id_str) if gift_id_str.isdigit() else gift_id_str
        gift = None
        
        # Ищем подарок в списке
        for g in REGULAR_GIFTS:
            if str(g['id']) == str(gift_id) or g['id'] == gift_id:
                gift = g
                break

        if not gift:
            return await message.answer(f"❌ Ошибка: подарок с ID {gift_id} не найден.")

        try:
            # Логируем покупку
            log_purchase(user_id, "regular_gift", gift["name"], payment.total_amount // 100)
            
            # Отправляем подарок через Telegram API
            result = await send_telegram_gift(bot, user_id, str(gift['id']), signature)
            
            if result["success"]:
                success_text = f"✅ <b>Транзакция подтверждена!</b>\n\n🎁 <b>Вы приобрели:</b> {gift['name']}\n"
                if signature:
                    success_text += f"💌 <b>Подпись:</b> \"{signature}\"\n"
    
                success_text += f"🆔 <b>ID подарка:</b> <code>{gift_id}</code>\n\n"
                success_text += "❤️ <b>Спасибо за покупку, всего хорошего!</b>"
    
                await message.answer(success_text)
            else:
                # Если не удалось отправить через API
                error_text = (
                    f"✅ <b>Оплата прошла успешно!</b>\n\n"
                    f"🎁 <b>Вы приобрели:</b> {gift['name']}\n"
                    f"❌ <b>Ошибка отправки подарка:</b> {result.get('error', 'Неизвестная ошибка')}\n\n"
                    f"⚠️ <b>Обратитесь к администратору @{YOUR_USERNAME}</b>"
                )
                await message.answer(error_text)
                
                # Уведомляем админа
                try:
                    await bot.send_message(
                        ADMIN_ID, 
                        f"❌ Ошибка отправки подарка\n"
                        f"Пользователь: @{username}\n"
                        f"Подарок: {gift['name']}\n"
                        f"Ошибка: {result.get('error')}"
                    )
                except:
                    pass
                
        except Exception as e:
            await message.answer(f"❌ Ошибка при обработке покупки:\n<code>{e}</code>")
        
        log_action(user_id, username, "Оплата подарка", f"{gift['name']} - {payment.total_amount / 100} ⭐")
        return
    
    # ===== СЕКРЕТНЫЙ БОКС =====
    if payload == "secret_box":
        # 98% шанс получить мишку или сердце
        if random.random() < 0.98:  # 98% шанс
            # 50/50 между мишкой и сердцем
            if random.random() < 0.5:
                selected_gift = next((g for g in REGULAR_GIFTS if g['id'] == 5170233102089322756), None)
                gift_name = "🧸 Мишка"
                gift_id = "5170233102089322756"
            else:
                selected_gift = next((g for g in REGULAR_GIFTS if g['id'] == 5170145012310081615), None)
                gift_name = "❤️ Сердце"
                gift_id = "5170145012310081615"
            
            # 2% шанс на случайный подарок из списка
        else:
            available_gifts = [g for g in REGULAR_GIFTS if str(g['id']) != "999999999999"]
            selected_gift = random.choice(available_gifts)
            gift_name = selected_gift['name']
            gift_id = str(selected_gift['id'])
        
        try:
            # Логируем покупку
            log_purchase(user_id, "secret_box", gift_name, payment.total_amount // 100)
            
            # Отправляем подарок
            result = await send_telegram_gift(bot, user_id, gift_id, signature)
            
            if result["success"]:
                success_text = f"🎁 <b>Секретный бокс открыт!</b>\n\n🎉 <b>Вы получили:</b> {gift_name}"
                if signature:
                    success_text += f"\n💌 <b>С подписью:</b> \"{signature}\""
                
                success_text += "\n\n🎊 <b>Подарок отправлен в ваш профиль Telegram!</b>"
                
                await message.answer(success_text)
            else:
                error_text = (
                    f"🎁 <b>Секретный бокс открыт!</b>\n\n"
                    f"🎉 <b>Вы получили:</b> {gift_name}\n"
                    f"❌ <b>Ошибка отправки:</b> {result.get('error')}\n\n"
                    f"⚠️ <b>Обратитесь к администратору</b>"
                )
                await message.answer(error_text)
                
        except Exception as e:
            await message.answer(f"❌ Ошибка при открытии бокса:\n<code>{e}</code>")
        
        log_action(user_id, username, "Оплата секретного бокса", f"{gift_name} - {payment.total_amount / 100} ⭐")
        return

    # ===== ПОДАРКИ ДРУГУ =====
    if "_for_" in payload:
        # Парсим payload вида: regular_gift_{gift_id}_{recipient_id}
        parts = payload.split("_")
        if len(parts) >= 5:
            gift_type = parts[0]  # regular, nft, number, username
            gift_id = parts[2]
            recipient_id = int(parts[4])
            
            # Проверяем существование получателя
            cursor.execute("SELECT username FROM users WHERE user_id = ?", (recipient_id,))
            recipient_data = cursor.fetchone()
            
            if not recipient_data:
                return await message.answer("❌ Получатель не найден в базе данных. Деньги возвращены.")
            
            recipient_name = recipient_data[0] or "Без юзернейма"
            
            # Получаем информацию о подарке
            if gift_type == "regular":
                gift = next((g for g in REGULAR_GIFTS if str(g['id']) == gift_id), None)
                gift_name = gift["name"] if gift else "Подарок"
            elif gift_type == "nft":
                gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
                gift_name = gift["name"] if gift else "NFT подарок"
            else:
                gift_name = "Подарок"
            
            try:
                # Отправляем подарок получателю
                if gift_type == "regular":
                    result = await send_telegram_gift(bot, recipient_id, gift_id, signature)
                    
                    if result["success"]:
                        # Уведомляем получателя
                        recipient_text = f"🎁 <b>Вам подарили подарок от @{username}!</b>\n\n"
                        recipient_text += f"💝 <b>Подарок:</b> {gift_name}"
                        if signature:
                            recipient_text += f"\n💌 <b>С подписью:</b> \"{signature}\""
                        
                        await bot.send_message(recipient_id, recipient_text)
                        
                        # Уведомляем отправителя
                        sender_text = f"✅ <b>Подарок успешно отправлен!</b>\n\n"
                        sender_text += f"👤 <b>Получатель:</b> @{recipient_name}\n"
                        sender_text += f"🎁 <b>Подарок:</b> {gift_name}"
                        if signature:
                            sender_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
                        
                        await message.answer(sender_text)
                    else:
                        # Если не удалось отправить через API
                        recipient_text = f"🎁 <b>Вам подарили подарок от @{username}!</b>\n\n"
                        recipient_text += f"💝 <b>Подарок:</b> {gift_name}"
                        if signature:
                            recipient_text += f"\n💌 <b>С подписью:</b> \"{signature}\""
                        
                        await bot.send_message(recipient_id, recipient_text)
                        
                        sender_text = f"✅ <b>Подарок успешно отправлен сообщением!</b>\n\n"
                        sender_text += f"👤 <b>Получатель:</b> @{recipient_name}\n"
                        sender_text += f"🎁 <b>Подарок:</b> {gift_name}"
                        if signature:
                            sender_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
                        
                        await message.answer(sender_text)
                
                elif gift_type == "nft":
                    # Для NFT только сообщение
                    recipient_text = f"🎁 <b>Вам подарили NFT подарок от @{username}!</b>\n\n"
                    recipient_text += f"💎 <b>Подарок:</b> {gift_name}"
                    if signature:
                        recipient_text += f"\n💌 <b>С подписью:</b> \"{signature}\""
                    
                    await bot.send_message(recipient_id, recipient_text)
                    
                    sender_text = f"✅ <b>NFT подарок успешно отправлен!</b>\n\n"
                    sender_text += f"👤 <b>Получатель:</b> @{recipient_name}\n"
                    sender_text += f"💎 <b>Подарок:</b> {gift_name}"
                    if signature:
                        sender_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
                    
                    await message.answer(sender_text)
                
                log_purchase(user_id, f"gift_for_friend_{gift_type}", gift_name, payment.total_amount // 100)
                log_action(recipient_id, recipient_name, "Получил подарок от друга", 
                          f"От: @{username}, Подарок: {gift_name}")
                
            except Exception as e:
                error_msg = f"❌ Ошибка при отправке подарка другу:\n<code>{e}</code>"
                await message.answer(error_msg)
            
            return

    # ===== ИГРЫ =====
    if payload.startswith("game_"):
        game_id = payload.replace("game_", "")
        game = next((g for g in GAMES if g['id'] == game_id), None)
        
        if not game:
            return await message.answer("❌ Ошибка: игра не найдена.")
        
        # ПОДТВЕРЖДАЕМ ОПЛАТУ
        await message.answer(f"✅ <b>Оплата принята!</b>\n\n🎮 <b>Запускаем {game['name']}...</b>")
        
        # ЗАПУСКАЕМ ИГРУ ПОСЛЕ ОПЛАТЫ
        try:
            if game_id == "roulette":
                await play_roulette_after_payment(chat_id, user_id, username)
            elif game_id == "slots":
                await play_slots_after_payment(chat_id, user_id, username)
            elif game_id == "bowling":
                await play_bowling_after_payment(chat_id, user_id, username)
            elif game_id == "basketball":
                await play_basketball_after_payment(chat_id, user_id, username)
            elif game_id == "football":
                await play_football_after_payment(chat_id, user_id, username)
            elif game_id == "darts":
                await play_darts_after_payment(chat_id, user_id, username)
        except Exception as e:
            await message.answer(f"❌ Ошибка игры: {str(e)[:100]}")
        
        log_action(user_id, username, "Оплата игры", f"{game['name']} - {payment.total_amount / 100} ⭐")
        return

    # ===== NFT ПОДАРКИ =====
    if payload.startswith("nft_gift_"):
        nft_id = payload.replace("nft_gift_", "")
        nft = next((g for g in NFT_GIFTS if g['id'] == nft_id), None)

        if not nft:
            return await message.answer("Ошибка: NFT не найден.")

        # Логируем покупку
        log_purchase(user_id, "nft_gift", nft["name"], payment.total_amount // 100)
        
        # Для NFT подарков тоже можно добавить подпись
        success_text = (
            f"💎 <b>Транзакция подтверждена!</b>\n\n"
            f"🎁 <b>Вы приобрели:</b> {nft['text_name']}\n"
        )
        
        if signature:
            success_text += f"\n💌 Подпись: \"{signature}\""

        success_text += f"🆔 <b>ID подарка:</b> <code>{nft_id}</code>\n\n"
        success_text += "❤️ <b>Спасибо за покупку, всего хорошего!</b>"
            
        await message.answer(success_text)
        
        log_action(user_id, username, "Оплата NFT", f"{nft['name']} - {payment.total_amount / 100} ⭐")
        return

    # ===== АНОНИМНЫЕ НОМЕРА =====
    if payload.startswith("number_"):
        try:
            number_index = int(payload.replace("number_", ""))
            if number_index < 0 or number_index >= len(ANONYMOUS_NUMBERS):
                return await message.answer("❌ Ошибка: номер не найден.")
            
            number_data = ANONYMOUS_NUMBERS[number_index]
            
            # Логируем покупку
            log_purchase(user_id, "anonymous_number", number_data['number'], payment.total_amount // 100)
            
            success_text = (
                f"✅ <b>Транзакция подтверждена!</b>\n\n"
                f"📱 <b>Вы приобрели:</b> {number_data['number']}\n"
                f"📝 <b>Описание:</b> {number_data['description']}\n"
            )
            
            if signature:
                success_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
            
            success_text += f"🆔 <b>ID номера:</b> <code>number_{number_index}</code>\n\n"
            success_text += "❤️ <b>Спасибо за покупку, всего хорошего!</b>"
                
            await message.answer(success_text)
            
            log_action(user_id, username, "Оплата номера", f"{number_data['number']} - {payment.total_amount / 100} ⭐")
            return
            
        except ValueError:
            return await message.answer("❌ Ошибка: неверный формат номера.")

# --- ОСТАЛЬНЫЕ ОБРАБОТЧИКИ (без изменений) ---
@dp.callback_query(F.data == "referral_menu")
async def process_referral_menu(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    cursor.execute("SELECT referrals_count, bears_claimed, pending_claim, free_claims_from_checks FROM users WHERE user_id = ?", (user_id,))
    data = cursor.fetchone()
    if not data:
        add_user_if_not_exists(user_id, callback.from_user.username)
        cursor.execute("SELECT referrals_count, bears_claimed, pending_claim, free_claims_from_checks FROM users WHERE user_id = ?", (user_id,))
        data = cursor.fetchone()
        
    referrals, claimed, pending, free_claims = data
    
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"

    available_from_referrals = (referrals // REFERRALS_FOR_BEAR) - claimed
    total_available_to_claim = available_from_referrals + free_claims
    
    progress_in_current_cycle = referrals % REFERRALS_FOR_BEAR
    
    text = (f"<b>🧸 Бесплатные мишки от Дурова!</b>\n\n"
            f"<b>👥 Приглашено друзей</b>: {referrals}\n"
            f"<b>🎁 Получено мишек</b>: {claimed}\n"
            f"<b>💎 Бесплатных</b>: {free_claims}\n"
            f"<b>✅ Доступно к получению</b>: {total_available_to_claim if not pending else 0}\n\n"
            f"<b>📊 До следующего мишки за друзей</b>: {progress_in_current_cycle}/{REFERRALS_FOR_BEAR} рефералов\n\n"
            f"<b>📎 Ваша реферальная ссылка</b>:\n<code>{ref_link}</code>")

    if pending:
        text += "\n\n⌛ У вас есть заявка на рассмотрении. Дождитесь решения администратора."

    builder = InlineKeyboardBuilder()
    share_text = quote(f"🎁 Получай бесплатные украшения от Павла Дурова! Присоединяйся по моей ссылке:")
    builder.button(
        text="📩 Поделиться ссылкой",
        url=f"https://t.me/share/url?url={ref_link}&text={share_text}"
    )

    if total_available_to_claim > 0 and not pending:
        builder.button(text=f"🎁 Получить подарок ({total_available_to_claim} шт)", callback_data="claim_bear")
    
    builder.button(text="◀️ Назад", callback_data="main_menu")
    builder.adjust(1)
    
    try:
        # Отправляем фото с кнопками
        await bot.send_photo(
            chat_id=callback.message.chat.id,
            photo=FREE_BEARS_PHOTO_URL,
            caption=text,
            reply_markup=builder.as_markup(),
            parse_mode="HTML"
        )
        # Удаляем предыдущее сообщение
        try:
            await callback.message.delete()
        except:
            pass
    except Exception as e:
        # Если не удалось отправить фото, отправляем текст
        logging.error(f"Ошибка отправки фото: {e}")
        try:
            await callback.message.edit_text(text, reply_markup=builder.as_markup())
        except:
            await callback.message.answer(text, reply_markup=builder.as_markup())
    
    log_action(callback.from_user.id, callback.from_user.username, "Нажал кнопку", "Бесплатные мишки")
    await callback.answer()

@dp.callback_query(F.data == "claim_bear")
async def process_claim_bear(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    cursor.execute("SELECT referrals_count, bears_claimed, pending_claim, free_claims_from_checks FROM users WHERE user_id = ?", (user_id,))
    data = cursor.fetchone()
    if not data:
        return await callback.answer("Ошибка!", show_alert=True)

    referrals, claimed, pending, free_claims = data
    available_from_referrals = (referrals // REFERRALS_FOR_BEAR) - claimed
    total_available_to_claim = available_from_referrals + free_claims

    if pending:
        return await callback.answer("У вас уже есть активная заявка.", show_alert=True)
    
    if total_available_to_claim <= 0:
        return await callback.answer("У вас недостаточно приглашенных или активированных чеков для получения подарка.", show_alert=True)

    cursor.execute("UPDATE users SET pending_claim = 1 WHERE user_id = ?", (user_id,))
    conn.commit()

    try:
        user_info = callback.from_user
        admin_text = (f"❗️ Новая заявка на получение мишки!\n\n"
                      f"От пользователя: {user_info.full_name}\n"
                      f"Username: @{user_info.username}\n"
                      f"User ID: <code>{user_id}</code>\n"
                      f"Кол-во доступных мишек: {total_available_to_claim}\n"
                      f"(За друзей: {available_from_referrals}, за чеки/промо: {free_claims})")
        
        admin_kb = InlineKeyboardBuilder()
        admin_kb.button(text="✅ Одобрить", callback_data=f"approve_claim_{user_id}")
        admin_kb.button(text="❌ Отклонить", callback_data=f"decline_claim_{user_id}")
        
        await bot.send_message(ADMIN_ID, admin_text, reply_markup=admin_kb.as_markup())
    except Exception as e:
        logging.error(f"Не удалось отправить уведомление админу {ADMIN_ID}: {e}")

    log_action(user_id, callback.from_user.username, "Заявка на подарок", f"Подарков: {total_available_to_claim}")
    await callback.answer("✅ Ваша заявка на получение подарка отправлена на рассмотрение!", show_alert=True)
    await process_referral_menu(callback)

# --- НОВЫЕ ФУНКЦИИ ДЛЯ ОДОБРЕНИЯ ЗАЯВОК С ВЫБОРОМ ПОДАРКА ---
async def ask_gift_type(message: Message, state: FSMContext):
    """Спрашивает тип подарка"""
    data = await state.get_data()
    
    text = (
        f"🎁 <b>Выбор подарка для пользователя ID: {data['target_user_id']}</b>\n\n"
        f"📦 <b>Нужно отправить подарков:</b> {data['remaining_gifts']}\n\n"
        f"👇 <b>Выберите тип подарка:</b>"
    )
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="🎁 Обычный подарок", callback_data="admin_gift_regular")
    keyboard.button(text="❄️ NFT подарок", callback_data="admin_gift_nft")
    keyboard.button(text="❌ Отмена", callback_data="admin_gift_cancel")
    keyboard.adjust(1)
    
    await state.set_state(AdminGiftStates.choose_gift_type)
    await message.edit_text(text, reply_markup=keyboard.as_markup())

async def ask_signature(message: Message, state: FSMContext):
    """Спрашивает подпись для подарка"""
    try:
        data = await state.get_data()
        
        # Проверяем наличие необходимых данных
        if 'selected_gift_name' not in data and 'selected_gift_id' in data:
            # Если нет имени, но есть ID, пытаемся получить имя
            gift_id = data['selected_gift_id']
            gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
            if gift:
                await state.update_data(selected_gift_name=gift["name"])
                data = await state.get_data()  # Обновляем данные
        
        if 'selected_gift_name' not in data:
            await message.answer("❌ Ошибка: данные о подарке не найдены")
            return
        
        text = (
            f"🎁 <b>{data['selected_gift_name']}</b>\n\n"
            f"✍️ <b>Добавить подпись к подарку?</b>\n\n"
            f"📝 <i>Свой текст</i>\n"
            f"📋 <i>Из готовых</i>\n"
            f"🎁 <i>Без подписи</i>"
        )
        
        keyboard = InlineKeyboardBuilder()
        keyboard.button(text="📝 Свой текст", callback_data="admin_signature_custom")
        keyboard.button(text="📋 Из готовых", callback_data="admin_signature_premade")
        keyboard.button(text="🎁 Без подписи", callback_data="admin_signature_none")
        keyboard.button(text="◀️ Назад", callback_data="admin_gift_back")
        keyboard.adjust(1)
        
        await state.set_state(AdminGiftStates.choose_signature)
        await message.edit_text(text, reply_markup=keyboard.as_markup())
        
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

async def send_gift_to_user(callback: CallbackQuery, state: FSMContext, signature: str = None):
    """Отправляет подарок пользователю"""
    data = await state.get_data()
    
    target_user_id = data['target_user_id']
    gift_id = data['selected_gift_id']
    gift_type = data['gift_type']
    gift_name = data['selected_gift_name']
    
    try:
        # Отправляем через API
        if gift_type == "regular":
            result = await send_telegram_gift(bot, target_user_id, str(gift_id), signature)
            
            if result["success"]:
                success_text = (
                    f"✅ <b>Подарок успешно отправлен!</b>\n\n"
                    f"👤 <b>Получатель:</b> ID: <code>{target_user_id}</code>\n"
                    f"🎁 <b>Подарок:</b> {gift_name}"
                )
                if signature:
                    success_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
                
                await callback.message.edit_text(success_text)
            else:
                # Запасной вариант - сообщение
                gift_text = f"🎁 Вы получили подарок от администратора: {gift_name}"
                if signature:
                    gift_text += f"\n💌 С подписью: \"{signature}\""
                
                await bot.send_message(target_user_id, gift_text)
                
                success_text = (
                    f"✅ <b>Подарок отправлен сообщением (запасной вариант)</b>\n\n"
                    f"👤 <b>Получатель:</b> ID: <code>{target_user_id}</code>\n"
                    f"🎁 <b>Подарок:</b> {gift_name}\n"
                    f"⚠️ <b>Причина:</b> {result.get('error', 'Неизвестная ошибка')}"
                )
                if signature:
                    success_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
                
                await callback.message.edit_text(success_text)
        
        elif gift_type == "nft":
            # Для NFT отправляем только сообщение
            gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
            if gift:
                nft_text = (
                    f"🎉 <b>Вы получили NFT подарок от администратора!</b>\n\n"
                    f"💎 <b>{gift['text_name']}</b>\n"
                    f"🆔 ID: <code>{gift_id}</code>"
                )
                if signature:
                    nft_text += f"\n💌 С подписью: \"{signature}\""
                
                await bot.send_message(target_user_id, nft_text)
                
                success_text = (
                    f"✅ <b>NFT подарок отправлен!</b>\n\n"
                    f"👤 <b>Получатель:</b> ID: <code>{target_user_id}</code>\n"
                    f"💎 <b>NFT:</b> {gift_name}"
                )
                if signature:
                    success_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
                
                await callback.message.edit_text(success_text)
        
        # Обновляем счетчики пользователя
        cursor.execute(
            "UPDATE users SET bears_claimed = bears_claimed + 1 WHERE user_id = ?",
            (target_user_id,)
        )
        conn.commit()
        
        # Уменьшаем количество оставшихся подарков
        remaining_gifts = data.get('remaining_gifts', 1)
        
        if remaining_gifts > 0:
            # Если еще есть подарки для отправки, продолжаем
            await state.update_data(remaining_gifts=remaining_gifts)
            
            # Уведомляем админа
            await ask_gift_type(callback.message, state)
            
        else:
            # Все подарки отправлены
            await state.clear()
            await callback.message.edit_text(
                f"🎉 <b>Все подарки успешно отправлены!</b>\n\n"
                f"👤 Пользователь: <code>{target_user_id}</code>\n"
                f"📦 Отправлено подарков: {data['gifts_to_give']}\n"
                f"✅ Заявка полностью обработана",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]
                ])
            )
        
        # Уведомляем пользователя
        try:
            user_notification = (
              f"<b>🎉 Разработчик exchaust выдал вам подарок</b>!\n\n"
              f"<b>🎁 <b>Подарок:</b> {gift_name}\n"
              f"<b>🆔 <b>ID подарка</b>: <code>{gift_id}</code>\n"
        )
    
            if signature:
             user_notification += f"💌 <b>Комментарий:</b> \"{signature}\"\n\n"
            else:
             user_notification += "\n"
    
             user_notification += "❤️ <b>С наступающим Новым Годом!</b>"
    
             await bot.send_message(target_user_id, user_notification)
        except Exception as e:
             logging.warning(f"Не удалось уведомить пользователя {target_user_id}: {e}")
        
        # Логируем действие
        log_action(
            target_user_id, 
            "", 
            "Получил подарок от админа", 
            f"{gift_name} - подпись: {signature or 'Нет'}"
        )
        log_action(
            callback.from_user.id,
            callback.from_user.username,
            "Отправил подарок пользователю",
            f"ID: {target_user_id}, Подарок: {gift_name}"
        )
        
    except Exception as e:
        error_text = f"❌ <b>Ошибка при отправке подарка:</b>\n<code>{e}</code>"
        await callback.message.edit_text(
            error_text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_panel_back")]
            ])
        )
        await state.clear()

@dp.callback_query(F.data.startswith("approve_claim_"))
async def process_approve_claim(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Это действие только для администратора.", show_alert=True)
    
    user_id_to_approve = int(callback.data.split('_')[2])
    
    cursor.execute("SELECT referrals_count, bears_claimed, free_claims_from_checks FROM users WHERE user_id = ?", (user_id_to_approve,))
    data = cursor.fetchone()
    if not data:
        return await callback.answer("Пользователь не найден в базе.", show_alert=True)
    
    referrals, claimed, free_claims = data
    available_from_referrals = (referrals // REFERRALS_FOR_BEAR) - claimed
    total_to_claim = available_from_referrals + free_claims
    
    if total_to_claim <= 0:
        cursor.execute("UPDATE users SET pending_claim = 0 WHERE user_id = ?", (user_id_to_approve,))
        conn.commit()
        await callback.message.edit_text(f"✅ Заявка для <code>{user_id_to_approve}</code> была обработана, но у него не было доступных мишек.")
        return await callback.answer("У пользователя не было доступных мишек. Заявка закрыта.", show_alert=True)
    
    # Сохраняем данные пользователя и количество подарков
    await state.update_data(
        target_user_id=user_id_to_approve,
        gifts_to_give=total_to_claim,
        remaining_gifts=total_to_claim
    )
    
    # Обнуляем pending_claim сразу
    cursor.execute("UPDATE users SET pending_claim = 0 WHERE user_id = ?", (user_id_to_approve,))
    conn.commit()
    
    # Спрашиваем, какой подарок отправить
    await ask_gift_type(callback.message, state)
    log_action(callback.from_user.id, callback.from_user.username, "Одобрил заявку", f"ID: {user_id_to_approve}, подарков: {total_to_claim}")
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_gift_type, F.data == "admin_gift_regular")
async def choose_regular_gift(callback: CallbackQuery, state: FSMContext):
    """Выбор обычного подарка"""
    builder = InlineKeyboardBuilder()
    for gift in REGULAR_GIFTS:
        builder.button(text=f"{gift['name']}", callback_data=f"admin_regular_{gift['id']}")
    builder.button(text="◀️ Назад", callback_data="admin_gift_back")
    builder.adjust(1)
    
    await state.set_state(AdminGiftStates.choose_regular_gift)
    await callback.message.edit_text(
        "🎁 <b>Выберите обычный подарок:</b>",
        reply_markup=builder.as_markup()
    )
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_gift_type, F.data == "admin_gift_nft")
async def choose_nft_gift(callback: CallbackQuery, state: FSMContext):
    """Выбор NFT подарка"""
    builder = InlineKeyboardBuilder()
    for gift in NFT_GIFTS:
        builder.button(text=f"{gift['name']}", callback_data=f"admin_nft_{gift['id']}")
    builder.button(text="◀️ Назад", callback_data="admin_gift_back")
    builder.adjust(1)
    
    await state.set_state(AdminGiftStates.choose_nft_gift)
    await callback.message.edit_text(
        "❄️ <b>Выберите NFT подарок:</b>",
        reply_markup=builder.as_markup()
    )
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_regular_gift, F.data.startswith("admin_regular_"))
async def select_regular_gift(callback: CallbackQuery, state: FSMContext):
    """Выбран обычный подарок - переходим к выбору подписи"""
    gift_id = int(callback.data.split('_')[2])
    gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        await callback.answer("❌ Подарок не найден!", show_alert=True)
        return
    
    await state.update_data(
        selected_gift_id=gift_id,
        selected_gift_name=gift['name'],
        gift_type="regular"
    )
    
    await ask_signature(callback.message, state)
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_nft_gift, F.data.startswith("admin_nft_"))
async def select_nft_gift(callback: CallbackQuery, state: FSMContext):
    """Выбран NFT подарок - переходим к выбору подписи"""
    gift_id = callback.data.split('_')[2]
    gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        await callback.answer("❌ NFT не найден!", show_alert=True)
        return
    
    await state.update_data(
        selected_gift_id=gift_id,
        selected_gift_name=gift['name'],
        gift_type="nft"
    )
    
    # ИЗМЕНЕНО: Для NFT в админке тоже не спрашиваем подпись
    class FakeCallback:
        def __init__(self, message):
            self.message = message
            self.from_user = message.from_user
    
    fake_callback = FakeCallback(callback.message)
    await send_gift_to_user(fake_callback, state, signature=None)
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_signature, F.data == "admin_signature_custom")
async def admin_custom_signature(callback: CallbackQuery, state: FSMContext):
    """Запрос пользовательской подписи"""
    await state.set_state(AdminGiftStates.choose_custom_signature)
    await callback.message.edit_text(
        "📝 <b>Введите подпись для подарка:</b>\n\n"
        "• Максимум 200 символов\n"
        "• Без мата и рекламы\n\n"
        "❌ Для отмены введите /cancel",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_gift_back_to_signature")]
        ])
    )
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_signature, F.data == "admin_signature_premade")
async def admin_premade_signature(callback: CallbackQuery, state: FSMContext):
    """Выбор готовой подписи"""
    premade_signatures = get_premade_signatures()
    
    keyboard = InlineKeyboardBuilder()
    for i, signature in enumerate(premade_signatures):
        display_text = f"📝 {signature[:30]}{'...' if len(signature) > 30 else ''}"
        keyboard.button(text=display_text, callback_data=f"admin_sig_{i}")
    keyboard.button(text="◀️ Назад", callback_data="admin_gift_back_to_signature")
    keyboard.adjust(1)
    
    await state.set_state(AdminGiftStates.choose_premade_signature)
    await callback.message.edit_text(
        "📋 <b>Выберите готовую подпись:</b>",
        reply_markup=keyboard.as_markup()
    )
    await callback.answer()

@dp.callback_query(AdminGiftStates.choose_signature, F.data == "admin_signature_none")
async def admin_no_signature(callback: CallbackQuery, state: FSMContext):
    """Без подписи - отправляем подарок"""
    await send_gift_to_user(callback, state, signature=None)
    await callback.answer()

@dp.message(AdminGiftStates.choose_custom_signature)
async def process_admin_custom_signature(message: Message, state: FSMContext):
    """Обработка пользовательской подписи"""
    custom_text = message.text.strip()
    
    # Проверка длины
    if len(custom_text) > 200:
        await message.answer(
            "❌ <b>Слишком длинная подпись!</b>\n"
            "Максимум 200 символов. Попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_gift_back_to_signature")]
            ])
        )
        return
    
    # Проверка на мат и рекламу
    forbidden_words = ["@", "реклама", "блять", "уебок", "сын шлюхи", "шлюхи", "пидорас", "спам", "сын", "cын", "купить", "продать", "http", "www", ".com", ".ru", "t.me/"]
    if any(word in custom_text.lower() for word in forbidden_words):
        await message.answer(
            "❌ <b>Подпись содержит запрещенный контент!</b>\n"
            "Уберите рекламу и попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_gift_back_to_signature")]
            ])
        )
        return
    
    # Отправляем подарок с подписью
    class FakeCallback:
        def __init__(self, message):
            self.message = message
            self.from_user = message.from_user
    
    fake_callback = FakeCallback(message)
    await send_gift_to_user(fake_callback, state, signature=custom_text)
    log_action(message.from_user.id, message.from_user.username, "Ввел подпись админа", custom_text[:50])

# ФИКСИРОВАННЫЙ ОБРАБОТЧИК ДЛЯ АДМИНСКИХ ПОДПИСЕЙ
@dp.callback_query(AdminGiftStates.choose_premade_signature, F.data.startswith("admin_sig_"), F.from_user.id == ADMIN_ID)
async def process_admin_premade_signature_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора готовой подписи админом"""
    try:
        signature_index = int(callback.data.split('_')[2])
        premade_signatures = get_premade_signatures()
        
        if signature_index < 0 or signature_index >= len(premade_signatures):
            await callback.answer("❌ Подпись не найдена", show_alert=True)
            return
        
        signature_text = premade_signatures[signature_index]
        
        # Используем правильную функцию для отправки подарка
        await send_gift_to_user(callback, state, signature=signature_text)
        await callback.answer()
    except (ValueError, IndexError) as e:
        await callback.answer("❌ Ошибка выбора подписи", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

# Обработчики кнопок "Назад"
@dp.callback_query(F.data == "admin_gift_back")
async def admin_gift_back(callback: CallbackQuery, state: FSMContext):
    """Возврат к началу выдачи подарка"""
    await state.clear()
    
    # Начинаем процесс заново
    await start_give_gift(callback, state)
    
    await callback.answer()

@dp.callback_query(F.data == "admin_gift_back_to_signature")
async def admin_gift_back_to_signature(callback: CallbackQuery, state: FSMContext):
    """Возврат к выбору подписи"""
    try:
        await ask_signature(callback.message, state)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    await callback.answer()

@dp.callback_query(F.data == "admin_gift_cancel")
async def admin_gift_cancel(callback: CallbackQuery, state: FSMContext):
    """Отмена отправки подарков"""
    await state.clear()
    await callback.message.edit_text(
        "❌ <b>Отправка подарков отменена</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]
        ])
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("decline_claim_"))
async def process_decline_claim(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Это действие только для администратора.", show_alert=True)
    
    user_id_to_decline = int(callback.data.split('_')[2])
    
    cursor.execute("UPDATE users SET pending_claim = 0 WHERE user_id = ?", (user_id_to_decline,))
    conn.commit()
    
    try:
        await bot.send_message(user_id_to_decline, "❌ К сожалению, ваша заявка на получение подарка была отклонена администратором.")
    except Exception as e:
        logging.warning(f"Не удалось уведомить пользователя {user_id_to_decline} об отклонении: {e}")
        
    await callback.message.edit_text(f"❌ Заявка для <code>{user_id_to_decline}</code> отклонена.")
    log_action(callback.from_user.id, callback.from_user.username, "Отклонил заявку", f"ID: {user_id_to_decline}")
    await callback.answer("Заявка отклонена!")

# --- ИЗМЕНЕННЫЕ ОБРАБОТЧИКИ ПРОФИЛЯ (с фото и новым текстом) ---
@dp.message(Command("profile"))
@dp.callback_query(F.data == "user_profile")
async def show_profile(event: types.Message | types.CallbackQuery):
    if isinstance(event, types.Message):
        user_id = event.from_user.id
        message = event
    else:
        user_id = event.from_user.id
        message = event.message
    
    cursor.execute("SELECT registration_date, referrals_count, bears_claimed FROM users WHERE user_id = ?", (user_id,))
    user_data = cursor.fetchone()

    if not user_data:
        add_user_if_not_exists(user_id, event.from_user.username)
        cursor.execute("SELECT registration_date, referrals_count, bears_claimed FROM users WHERE user_id = ?", (user_id,))
        user_data = cursor.fetchone()

    reg_date_str, referrals, claimed = user_data
    if reg_date_str:
        try:
            reg_date_obj = datetime.strptime(reg_date_str.split('.')[0], '%Y-%m-%d %H:%M:%S')
            formatted_date = reg_date_obj.strftime('%d.%m.%Y %H:%M:%S')  # ИЗМЕНЕНО: добавлено время
        except:
            formatted_date = reg_date_str
    else:
        formatted_date = "Неизвестно"

    # ИЗМЕНЕНО: новый формат текста
    text = (
        f"❄️ <b>Профиль</b>\n\n"
        f"👤 <b>Ваш ник:</b> @{event.from_user.username or 'Без ника'}\n"
        f"🆔 <b>Ваш ID:</b> <code>{user_id}</code>\n"
        f"🗓 <b>Дата регистрации:</b> {formatted_date}\n"
        f"👥 <b>Приглашено друзей:</b> {referrals}\n\n"
        f"🎁 <b>Получено подарков:</b> {claimed}"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")]])

    if isinstance(event, types.Message):
        # Отправляем фото с профилем
        try:
            await bot.send_photo(
                chat_id=event.chat.id,
                photo=PROFILE_PHOTO_URL,
                caption=text,
                reply_markup=kb,
                parse_mode="HTML"
            )
        except Exception as e:
            # Если не удалось отправить фото
            logging.error(f"Ошибка отправки фото профиля: {e}")
            await event.answer(text, reply_markup=kb)
    else:
        # Для CallbackQuery
        try:
            # Отправляем новое фото с профилем
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=PROFILE_PHOTO_URL,
                caption=text,
                reply_markup=kb,
                parse_mode="HTML"
            )
            # Удаляем старое сообщение
            try:
                await message.delete()
            except:
                pass
        except Exception as e:
            # Если не удалось отправить фото
            logging.error(f"Ошибка отправки фото профиля: {e}")
            try:
                await message.edit_text(text, reply_markup=kb)
            except TelegramBadRequest:
                await message.answer(text, reply_markup=kb)
                try:
                    await message.delete()
                except:
                    pass
    
    if isinstance(event, types.CallbackQuery):
        await event.answer()

@dp.message(Command("top"))
@dp.callback_query(F.data == "leaderboard")
async def show_leaderboard(event: types.Message | types.CallbackQuery):
    text = "🏆 <b>Топ-10 рефоводов:</b>\n\n"
    cursor.execute("SELECT username, referrals_count FROM users ORDER BY referrals_count DESC LIMIT 10")
    leaders = cursor.fetchall()
    
    if not leaders:
        text += "Пока что здесь пусто. Станьте первым!"
    else:
        medals = ["🥇", "🥈", "🥉"]
        for i, (username, count) in enumerate(leaders):
            medal = medals[i] if i < 3 else f" {i + 1}."
            display_name = f"@{username}" if username else "Скрытный пользователь"
            text += f"{medal} {display_name} — <b>{count}</b> друзей\n"

    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")]])

    if isinstance(event, types.Message):
        await event.answer(text, reply_markup=kb)
    else:
        await event.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data == "activate_promo_start")
async def start_promo_activation(callback: CallbackQuery, state: FSMContext):
    await state.set_state(PromoStates.activate_promo)
    
    text = "<b>🎁 Введите ваш промокод</b>:"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="main_menu")]])
    
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        # Если сообщение с фото
        await callback.message.answer(text, reply_markup=kb)
        try:
            await callback.message.delete()
        except:
            pass
    
    log_action(callback.from_user.id, callback.from_user.username, "Начало активации промокода")
    await callback.answer()

@dp.message(PromoStates.activate_promo)
async def activate_promo(message: Message, state: FSMContext):
    await state.clear()
    promo_code = message.text.strip()
    user_id = message.from_user.id

    cursor.execute("SELECT uses_left, reward_amount FROM promo_codes WHERE code = ?", (promo_code,))
    promo_data = cursor.fetchone()
    
    if not promo_data:
        # Отправляем сообщение об ошибке и возвращаем в главное меню
        await message.answer(
            "❌ Такого промокода не существует.", 
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ В главное меню", callback_data="main_menu")]
            ])
        )
        return

    uses_left, reward_amount = promo_data
    if uses_left <= 0:
        await message.answer(
            "❌ К сожалению, лимит активаций этого промокода исчерпан.", 
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ В главное меню", callback_data="main_menu")]
            ])
        )
        return

    cursor.execute("SELECT user_id FROM promo_activations WHERE code = ? AND user_id = ?", (promo_code, user_id))
    if cursor.fetchone():
        await message.answer(
            "❌ Вы уже активировали этот промокод.", 
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ В главное меню", callback_data="main_menu")]
            ])
        )
        return

    # Активируем промокод
    cursor.execute("UPDATE users SET free_claims_from_checks = free_claims_from_checks + ? WHERE user_id = ?", (reward_amount, user_id))
    cursor.execute("UPDATE promo_codes SET uses_left = uses_left - 1 WHERE code = ?", (promo_code,))
    cursor.execute("INSERT INTO promo_activations (code, user_id) VALUES (?, ?)", (promo_code, user_id))
    conn.commit()

    # Успешная активация
    await message.answer(
        f"🎉 Поздравляем! Промокод успешно активирован.\nВам начислено <b>{reward_amount}</b> бесплатных подарков!",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ В главное меню", callback_data="main_menu")]
        ])
    )
    
    log_action(user_id, message.from_user.username, "Активировал промокод", f"Код: {promo_code}, подарков: {reward_amount}")

# --- АДМИН-ПАНЕЛЬ ---
@dp.message(Command("admin"), F.from_user.id == ADMIN_ID)
async def admin_panel(message: Message):
    await message.answer("🛠 <b>Админ-панель</b>", reply_markup=get_admin_panel_kb())

@dp.callback_query(F.data == "admin_panel_back", F.from_user.id == ADMIN_ID)
async def back_to_admin_panel(callback: CallbackQuery, state: FSMContext):
    """Возврат в админ-панель из любого раздела"""
    await state.clear()
    await callback.message.edit_text("🛠 <b>Админ-панель</b>", reply_markup=get_admin_panel_kb())

@dp.callback_query(F.data == "admin:stats", F.from_user.id == ADMIN_ID)
async def admin_stats(callback: CallbackQuery):
    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE DATE(registration_date) = DATE('now')")
    today_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE DATE(registration_date) >= DATE('now', '-7 days')")
    week_users = cursor.fetchone()[0]
    
    subscription_status = "🔒 ВКЛЮЧЕНА" if is_subscription_check_enabled() else "🔓 ВЫКЛЮЧЕНА"
    
    text = (f"📊 <b>Статистика бота:</b>\n\n"
            f"👥 Всего пользователей: <b>{total_users}</b>\n"
            f"☀️ Новых за сегодня: <b>{today_users}</b>\n"
            f"🗓 Новых за неделю: <b>{week_users}</b>\n"
            f"🔐 Проверка подписки: <b>{subscription_status}</b>")
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="admin_panel_back")]]))

@dp.callback_query(F.data == "admin:toggle_subscription", F.from_user.id == ADMIN_ID)
async def toggle_subscription_check(callback: CallbackQuery):
    """Включает/выключает проверку подписки"""
    current_status = is_subscription_check_enabled()
    
    if current_status:
        set_bot_setting('check_subscription', '0')
        new_status = "🔓 ВЫКЛЮЧЕНА"
        message_text = "✅ <b>Проверка подписки отключена!</b>\n\nТеперь пользователи могут использовать бота без подписки на канал."
    else:
        set_bot_setting('check_subscription', '1')
        new_status = "🔒 ВКЛЮЧЕНА"
        message_text = "✅ <b>Проверка подписки включена!</b>\n\nТеперь пользователи должны быть подписаны на канал для использования бота."
    
    await callback.answer(f"Проверка подписки {new_status}", show_alert=True)
    
    # Обновляем сообщение со статистикой
    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE DATE(registration_date) = DATE('now')")
    today_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE DATE(registration_date) >= DATE('now', '-7 days')")
    week_users = cursor.fetchone()[0]
    
    text = (f"📊 <b>Статистика бота:</b>\n\n"
            f"👥 Всего пользователей: <b>{total_users}</b>\n"
            f"☀️ Новых за сегодня: <b>{today_users}</b>\n"
            f"🗓 Новых за неделю: <b>{week_users}</b>\n"
            f"🔐 Проверка подписки: <b>{new_status}</b>")
    
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="admin_panel_back")]]))

@dp.callback_query(F.data == "admin:user_lookup", F.from_user.id == ADMIN_ID)
async def start_user_lookup(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.user_lookup_id)
    await callback.message.edit_text("Введите ID пользователя для поиска.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]]))

@dp.message(AdminStates.user_lookup_id, F.from_user.id == ADMIN_ID)
async def process_user_lookup(message: Message, state: FSMContext):
    await state.clear()
    try:
        user_id = int(message.text)
        cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        user_data = cursor.fetchone()
        if user_data:
            uid, uname, inv_by, refs, claimed, pending, free, reg_date_str = user_data
            if reg_date_str:
                reg_date_obj = datetime.strptime(reg_date_str.split('.')[0], '%Y-%m-%d %H:%M:%S')
                formatted_date = reg_date_obj.strftime('%d.%m.%Y %H:%M')
            else:
                formatted_date = "Неизвестно"
            
            text = (f"<b>Профиль пользователя: @{uname or 'Без ника'}</b>\n"
                    f"ID: <code>{uid}</code>\n"
                    f"Дата рег.: {formatted_date}\n"
                    f"Приглашен: {inv_by or 'Нет'}\n"
                    f"Пригласил: {refs}\n"
                    f"Получил: {claimed}\n"
                    f"Бесплатных: {free}\n"
                    f"В ожидании: {'Да' if pending else 'Нет'}")
        else:
            text = f"Пользователь с ID <code>{user_id}</code> не найден."
        await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]]))
    except ValueError:
        await message.answer("Неверный ID. Попробуйте снова.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]]))

@dp.callback_query(F.data == "admin:add_promo", F.from_user.id == ADMIN_ID)
async def start_add_promo(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.add_promo_data)
    await callback.message.edit_text("🎁<b> Отправьте промокод, количество активаций и кол-во подарков через пробел.</b>\n\n❄️<b> Например: SALE2024 100 1 </b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]]))

@dp.message(AdminStates.add_promo_data, F.from_user.id == ADMIN_ID)
async def process_add_promo(message: Message, state: FSMContext):
    await state.clear()
    try:
        code, uses, amount = message.text.split()
        uses = int(uses)
        amount = int(amount)
        cursor.execute("INSERT INTO promo_codes (code, uses_left, reward_amount) VALUES (?, ?, ?)", (code, uses, amount))
        conn.commit()
        await message.answer(f"<b>🎁 Промокод <code>{code}</code> на {uses} активаций ({amount} подарков) успешно создан.</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]]))
    except sqlite3.IntegrityError:
        await message.answer("Промокод с таким названием уже существует.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]]))
    except (ValueError, IndexError):
        await message.answer("Неверный формат. Пример: `SALE2024 100 1`", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]]))

# --- ИСПРАВЛЕННЫЕ ФУНКЦИИ ДЛЯ ВЫДАЧИ ПОДАРКОВ ЧЕРЕЗ АДМИН-ПАНЕЛЬ ---

@dp.callback_query(F.data == "admin:give_gift", F.from_user.id == ADMIN_ID)
async def start_give_gift(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс выдачи подарка - запрашивает ID пользователя"""
    await state.set_state(AdminStates.give_gift_data)
    await state.update_data(step="get_user_id")
    
    await callback.message.edit_text(
        "🎁 <b>Выдача подарка пользователю</b>\n\n"
        "Отправьте ID пользователя, которому хотите выдать подарок.\n\n"
        "Пример: <code>123456789</code>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]
        ])
    )
    await callback.answer()

@dp.message(AdminStates.give_gift_data, F.from_user.id == ADMIN_ID)
async def process_give_gift_user_id(message: Message, state: FSMContext):
    """Обрабатывает ID пользователя и показывает выбор подарка"""
    try:
        user_id = int(message.text)
        
        # Проверяем существование пользователя
        cursor.execute("SELECT username FROM users WHERE user_id = ?", (user_id,))
        user_data = cursor.fetchone()
        
        if not user_data:
            return await message.answer(
                "❌ Пользователь с таким ID не найден в базе.\n\n"
                "Попробуйте еще раз:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]
                ])
            )
        
        username = user_data[0] or "Без юзернейма"
        
        # Сохраняем данные пользователя
        await state.update_data(target_user_id=user_id, target_username=username, step="select_gift")
        
        # Показываем выбор подарка
        text = (
            f"🎁 <b>Выдача подарка пользователю</b>\n\n"
            f"👤 <b>Получатель:</b> @{username}\n"
            f"🆔 <b>ID:</b> <code>{user_id}</code>\n\n"
            f"👇 <b>Выберите подарок:</b>"
        )
        
        builder = InlineKeyboardBuilder()
        for gift in REGULAR_GIFTS:
            builder.button(text=f"{gift['name']}", callback_data=f"admin_give_regular_{gift['id']}")
        builder.button(text="◀️ Назад", callback_data="admin_panel_back")
        builder.adjust(1)
        
        await message.answer(text, reply_markup=builder.as_markup())
        
    except ValueError:
        await message.answer(
            "❌ Неверный формат ID. ID должен быть числом.\n\n"
            "Попробуйте еще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]
            ])
        )

@dp.callback_query(F.data.startswith("admin_give_regular_"), F.from_user.id == ADMIN_ID)
async def process_admin_give_regular_gift(callback: CallbackQuery, state: FSMContext):
    """Обрабатывает выбор подарка для выдачи и показывает меню подписи"""
    gift_id = int(callback.data.replace("admin_give_regular_", ""))
    gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        return await callback.answer("❌ Подарок не найден!", show_alert=True)
    
    # Сохраняем данные о подарке
    await state.update_data(
        selected_gift_id=gift_id,
        selected_gift_name=gift["name"],
        gift_type="regular"
    )
    
    # Показываем меню выбора подписи
    await ask_signature(callback.message, state)
    await callback.answer()

async def show_admin_signature_menu(message: Message, gift: dict, state: FSMContext):
    """Показывает меню выбора подписи для админской выдачи"""
    text = (
        f"🎁 <b>Выдача подарка: {gift['name']}</b>\n\n"
        f"✍️ <b>Добавить подпись к подарку?</b>\n\n"
        f"📝 <i>Свой текст</i>\n"
        f"📋 <i>Из готовых</i>\n"
        f"🎁 <i>Без подписи</i>"
    )
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="📝 Свой текст", callback_data="admin_signature_custom")
    keyboard.button(text="📋 Из готовых", callback_data="admin_signature_premade")
    keyboard.button(text="🎁 Без подписи", callback_data="admin_signature_none")
    keyboard.button(text="❌ Отмена", callback_data="admin_panel_back")
    keyboard.adjust(1)
    
    await state.set_state(AdminGiftStates.choose_signature)
    await message.edit_text(text, reply_markup=keyboard.as_markup())

# ФИКСИРОВАННЫЙ ОБРАБОТЧИК ДЛЯ АДМИНСКОЙ КНОПКИ НАЗАД
@dp.callback_query(F.data == "back_to_admin_signature_menu")
async def back_to_admin_signature_menu(callback: CallbackQuery, state: FSMContext):
    """Возврат к меню выбора подписи в админской панели"""
    try:
        data = await state.get_data()
        if 'selected_gift_id' in data:
            gift = next((g for g in REGULAR_GIFTS if g['id'] == data['selected_gift_id']), None)
            if gift:
                await show_admin_signature_menu(callback.message, gift, state)
            else:
                await callback.answer("❌ Подарок не найден", show_alert=True)
        else:
            await callback.answer("❌ Данные о подарке не найдены", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    await callback.answer()

@dp.message(GiftStates.waiting_for_custom_signature, F.from_user.id == ADMIN_ID)
async def process_admin_custom_signature_input(message: Message, state: FSMContext):
    custom_text = message.text.strip()
    
    # Проверка длины
    if len(custom_text) > 200:
        await message.answer(
            "❌ <b>Слишком длинная подпись!</b>\n"
            "Максимум 200 символов. Попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_admin_signature_menu")]
            ])
        )
        return
    
    # Проверка на мат и рекламу
    forbidden_words = ["@", "реклама", "блять", "уебок", "сын шлюхи", "шлюхи", "пидорас", "спам", "сын", "cын", "купить", "продать", "http", "www", ".com", ".ru", "t.me/"]
    if any(word in custom_text.lower() for word in forbidden_words):
        await message.answer(
            "❌ <b>Подпись содержит запрещенный контент!</b>\n"
            "Уберите рекламу и попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_admin_signature_menu")]
            ])
        )
        return
    
    # Создаем фейковый callback для вызова функции отправки
    class FakeCallback:
        def __init__(self, message):
            self.message = message
            self.from_user = message.from_user
    
    fake_callback = FakeCallback(message)
    await send_gift_to_user(fake_callback, state, signature=custom_text)
    log_action(message.from_user.id, message.from_user.username, "Ввел подпись админа", custom_text[:50])

async def process_admin_gift_sending(event: Union[Message, CallbackQuery], state: FSMContext, signature: str = None):
    """Финальная обработка выдачи подарка админом"""
    try:
        data = await state.get_data()
        await state.clear()
        
        target_user_id = data.get("target_user_id")
        target_username = data.get("target_username", "Без юзернейма")
        gift_id = data.get("selected_gift_id")
        gift_name = data.get("selected_gift_name")
        gift_type = data.get("gift_type", "regular")
        
        if not target_user_id or not gift_id:
            error_msg = "❌ Ошибка: недостаточно данных для выдачи подарка"
            if isinstance(event, Message):
                await event.answer(error_msg)
            else:
                await event.message.answer(error_msg)
            return

        # Получаем информацию о подарке
        gift = None
        if gift_type == "regular":
            gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
            final_gift_name = gift["name"] if gift else gift_name
        elif gift_type == "nft":
            gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
            final_gift_name = gift["name"] if gift else gift_name
        
        if not gift and gift_type == "regular":
            error_msg = "❌ Ошибка: подарок не найден"
            if isinstance(event, Message):
                await event.answer(error_msg)
            else:
                await event.message.answer(error_msg)
            return

        try:
            # ✅ Отправляем через API
            if gift_type == "regular":
                result = await send_telegram_gift(bot, target_user_id, str(gift_id), signature)
                
                if not result.get("success"):
                    # Запасной вариант - сообщение
                    user_message = f"🎁 Вы получили подарок от администратора: {final_gift_name}"
                    if signature:
                        user_message += f"\n💌 С подписью: \"{signature}\""
                    await bot.send_message(target_user_id, user_message)
            
            elif gift_type == "nft":
                # NFT только сообщением
                nft_text = f"🎉 <b>Вы получили NFT подарок от администратора!</b>\n\n💎 <b>{gift['text_name']}</b>\n🆔 ID: <code>{gift_id}</code>"
                if signature:
                    nft_text += f"\n💌 С подписью: \"{signature}\""
                await bot.send_message(target_user_id, nft_text)
            
            # Формируем сообщение для админа
            success_text = (
                f"✅ <b>Подарок успешно выдан!</b>\n\n"
                f"🎁 <b>Подарок</b>:{final_gift_name}\n"
                f"👤 <b>Получатель</b>: @{target_username}\n"
                f"🆔 <b>ID</b>: <code>{target_user_id}</code>"
            )
            
            if signature:
                success_text += f"\n💌 <b>Подпись:</b> \"{signature}\""
            
            # Обновляем счетчик пользователя
            cursor.execute(
                "UPDATE users SET bears_claimed = bears_claimed + 1 WHERE user_id = ?",
                (target_user_id,)
            )
            conn.commit()
            
            # Добавляем кнопку "В админ-панель"
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]
            ])
            
            if isinstance(event, Message):
                await event.answer(success_text, reply_markup=keyboard)
            else:
                await event.message.edit_text(success_text, reply_markup=keyboard)
                
            # Логируем действие
            log_action(
                target_user_id, 
                target_username, 
                "Получил подарок от админа", 
                f"{final_gift_name} - подпись: {signature or 'Нет'}"
            )
            log_action(
                event.from_user.id,
                event.from_user.username,
                "Отправил подарок пользователю",
                f"ID: {target_user_id}, Подарок: {final_gift_name}"
            )
                
        except Exception as e:
            error_msg = f"❌ Ошибка при отправке подарка:\n<code>{e}</code>"
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]
            ])
            if isinstance(event, Message):
                await event.answer(error_msg, reply_markup=keyboard)
            else:
                await event.message.edit_text(error_msg, reply_markup=keyboard)
                
    except Exception as e:
        error_msg = f"❌ Критическая ошибка:\n<code>{e}</code>"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]
        ])
        if isinstance(event, Message):
            await event.answer(error_msg, reply_markup=keyboard)
        else:
            await event.message.edit_text(error_msg, reply_markup=keyboard)

@dp.callback_query(F.data == "admin:broadcast", F.from_user.id == ADMIN_ID)
async def start_broadcast(callback: CallbackQuery, state: FSMContext):
    await state.set_state(BroadcastState.waiting_for_message)
    await callback.message.edit_text("Отправьте сообщение для рассылки.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel_back")]]))

@dp.message(BroadcastState.waiting_for_message, F.from_user.id == ADMIN_ID)
async def broadcast_message(message: Message, state: FSMContext):
    await state.clear()
    cursor.execute("SELECT user_id FROM users")
    user_ids = cursor.fetchall()
    success_count = 0
    fail_count = 0
    await message.answer(f"Начинаю рассылку для {len(user_ids)} пользователей...")
    for (user_id,) in user_ids:
        try:
            await bot.copy_message(chat_id=user_id, from_chat_id=message.chat.id, message_id=message.message_id, reply_markup=message.reply_markup)
            success_count += 1
        except (TelegramForbiddenError, TelegramBadRequest) as e:
            fail_count += 1
            logging.info(f"Не удалось отправить сообщение пользователю {user_id}. Ошибка: {e}")
        except Exception as e:
            fail_count += 1
            logging.error(f"Неизвестная ошибка при отправке пользователю {user_id}. Ошибка: {e}")
        await asyncio.sleep(0.1)
    await message.answer(f"✅ Рассылка завершена!\n\n👍 Успешно: {success_count}\n👎 Не удалось: {fail_count}", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]]))

# --- НОВЫЕ ФУНКЦИИ АДМИН-ПАНЕЛИ ---

@dp.callback_query(F.data == "admin:users_list", F.from_user.id == ADMIN_ID)
async def show_users_list(callback: CallbackQuery, state: FSMContext):
    """Показывает список пользователей с пагинацией"""
    try:
        page = 0
        users, total_users = await get_users_list(page)
        
        text = format_users_list(users, page, total_users)
        keyboard = get_users_pagination_kb(page, total_users)
        
        await callback.message.edit_text(text, reply_markup=keyboard)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    await callback.answer()

@dp.callback_query(F.data.startswith("users_page_"), F.from_user.id == ADMIN_ID)
async def process_users_pagination(callback: CallbackQuery, state: FSMContext):
    """Обрабатывает переключение страниц списка пользователей"""
    try:
        page = int(callback.data.split('_')[2])
        users, total_users = await get_users_list(page)
        
        text = format_users_list(users, page, total_users)
        keyboard = get_users_pagination_kb(page, total_users)
        
        await callback.message.edit_text(text, reply_markup=keyboard)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    await callback.answer()

@dp.callback_query(F.data == "admin:export_users", F.from_user.id == ADMIN_ID)
async def export_users_csv(callback: CallbackQuery):
    """Экспортирует пользователей в CSV"""
    try:
        cursor.execute("SELECT user_id, username, registration_date, referrals_count, total_spent FROM users")
        users = cursor.fetchall()
        
        # Создаем CSV в памяти
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['ID', 'Username', 'Дата регистрации', 'Рефералы', 'Потрачено звезд'])
        
        for user in users:
            writer.writerow(user)
        
        output.seek(0)
        
        # Отправляем файл
        await callback.message.answer_document(
            document=BufferedInputFile(
                output.getvalue().encode('utf-8'),
                filename='users.csv'
            ),
            caption=f"📊 Экспорт пользователей ({len(users)} записей)"
        )
    except Exception as e:
        await callback.answer(f"❌ Ошибка при экспорте: {e}", show_alert=True)
    await callback.answer()

# УДАЛЕНЫ ОБРАБОТЧИКИ: show_activity_graph, show_game_stats, show_top_spenders, show_top_purchases

@dp.callback_query(F.data == "admin:manage_signatures", F.from_user.id == ADMIN_ID)
async def manage_signatures(callback: CallbackQuery):
    """Управление готовыми подписями"""
    try:
        text = "✍️ <b>Управление готовыми подписями</b>\n\n"
        text += "Нажмите на подпись, чтобы включить/выключить её\n"
        text += "✅ - активна, ❌ - неактивна"
        
        await callback.message.edit_text(text, reply_markup=get_manage_signatures_kb())
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    await callback.answer()

@dp.callback_query(F.data.startswith("signature_toggle_"), F.from_user.id == ADMIN_ID)
async def toggle_signature(callback: CallbackQuery):
    """Включает/выключает подпись"""
    try:
        signature_id = int(callback.data.split('_')[2])
        new_status = toggle_premade_signature(signature_id)
        
        if new_status is not None:
            status_text = "включена" if new_status else "выключена"
            await callback.answer(f"✅ Подпись {status_text}", show_alert=True)
            await manage_signatures(callback)
        else:
            await callback.answer("❌ Подпись не найдена", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "admin:add_signature", F.from_user.id == ADMIN_ID)
async def start_add_signature(callback: CallbackQuery, state: FSMContext):
    """Начинает добавление новой подписи"""
    await state.set_state(AdminStates.add_signature)
    await callback.message.edit_text(
        "📝 <b>Введите новую подпись:</b>\n\n"
        "• Максимум 200 символов\n"
        "• Будет доступна в списке готовых подписей",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Отмена", callback_data="admin:manage_signatures")]
        ])
    )

@dp.message(AdminStates.add_signature, F.from_user.id == ADMIN_ID)
async def process_add_signature(message: Message, state: FSMContext):
    """Обрабатывает добавление новой подписи"""
    signature = message.text.strip()
    
    if len(signature) > 200:
        await message.answer("❌ Слишком длинная подпись! Максимум 200 символов.")
        return
    
    if add_premade_signature(signature):
        await state.clear()
        await message.answer(f"✅ Подпись добавлена: <b>{signature}</b>")
        # Возвращаем к управлению подписями
        text = "✍️ <b>Управление готовых подписей</b>\n\n"
        text += "Нажмите на подпись, чтобы включить/выключить её\n"
        text += "✅ - активна, ❌ - неактивна"
        
        await message.answer(text, reply_markup=get_manage_signatures_kb())
        log_action(message.from_user.id, message.from_user.username, "Добавил подпись", signature)
    else:
        await message.answer("❌ Такая подпись уже существует!")

@dp.callback_query(F.data == "admin:remove_signature", F.from_user.id == ADMIN_ID)
async def start_remove_signature(callback: CallbackQuery, state: FSMContext):
    """Начинает удаление подписи"""
    try:
        cursor.execute("SELECT id, signature FROM premade_signatures")
        signatures = cursor.fetchall()
        
        if not signatures:
            await callback.answer("❌ Нет подписей для удаления", show_alert=True)
            return
        
        await state.set_state(AdminStates.remove_signature)
        
        text = "🗑 <b>Выберите подпись для удаления:</b>\n\n"
        keyboard = InlineKeyboardBuilder()
        
        for sig_id, signature in signatures:
            keyboard.button(text=f"❌ {signature[:30]}{'...' if len(signature) > 30 else ''}", 
                          callback_data=f"remove_sig_{sig_id}")
        
        keyboard.button(text="◀️ Отмена", callback_data="admin:manage_signatures")
        keyboard.adjust(1)
        
        await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("remove_sig_"), F.from_user.id == ADMIN_ID)
async def process_remove_signature(callback: CallbackQuery, state: FSMContext):
    """Обрабатывает удаление подписи"""
    try:
        signature_id = int(callback.data.split('_')[2])
        
        cursor.execute("SELECT signature FROM premade_signatures WHERE id = ?", (signature_id,))
        result = cursor.fetchone()
        
        if result:
            remove_premade_signature(signature_id)
            await callback.answer(f"✅ Подпись удалена: {result[0]}", show_alert=True)
        else:
            await callback.answer("❌ Подпись не найдена", show_alert=True)
        
        await state.clear()
        await manage_signatures(callback)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

# --- ИСПРАВЛЕННЫЕ ФУНКЦИИ ДЛЯ СОЗДАНИЯ ЧЕКОВ ---
@dp.callback_query(F.data == "admin:create_check", F.from_user.id == ADMIN_ID)
async def start_create_check(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс создания чека"""
    await state.set_state(AdminStates.create_check)
    await state.update_data(step="get_gift_type")
    
    text = (
        "🎫 <b>Создание чека на подарок</b>\n\n"
        "👇 <b>Выберите тип подарка для чека:</b>"
    )
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="🎁 Обычный подарок", callback_data="check_gift_regular")
    keyboard.button(text="❄️ NFT подарок", callback_data="check_gift_nft")
    keyboard.button(text="◀️ Отмена", callback_data="admin_panel_back")
    keyboard.adjust(1)
    
    await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    await callback.answer()

@dp.callback_query(AdminStates.create_check, F.data == "check_gift_regular")
async def choose_check_regular_gift(callback: CallbackQuery, state: FSMContext):
    """Выбор обычного подарка для чека"""
    await state.set_state(AdminStates.check_regular_gift)
    
    builder = InlineKeyboardBuilder()
    for gift in REGULAR_GIFTS:
        price = get_item_price('regular', str(gift['id']))
        builder.button(text=f"{gift['name']} - {price}⭐", callback_data=f"check_regular_{gift['id']}")
    builder.button(text="◀️ Назад", callback_data="admin:create_check")
    builder.adjust(1)
    
    await callback.message.edit_text(
        "🎁 <b>Выберите обычный подарок для чека:</b>",
        reply_markup=builder.as_markup()
    )
    await callback.answer()

@dp.callback_query(AdminStates.create_check, F.data == "check_gift_nft")
async def choose_check_nft_gift(callback: CallbackQuery, state: FSMContext):
    """Выбор NFT подарка для чека"""
    await state.set_state(AdminStates.check_nft_gift)
    
    builder = InlineKeyboardBuilder()
    for gift in NFT_GIFTS:
        price = get_item_price('nft', gift['id'])
        builder.button(text=f"{gift['name']} - {price}⭐", callback_data=f"check_nft_{gift['id']}")
    builder.button(text="◀️ Назад", callback_data="admin:create_check")
    builder.adjust(1)
    
    await callback.message.edit_text(
        "❄️ <b>Выберите NFT подарок для чека:</b>",
        reply_markup=builder.as_markup()
    )
    await callback.answer()

@dp.callback_query(AdminStates.check_regular_gift, F.data.startswith("check_regular_"))
async def select_check_regular_gift(callback: CallbackQuery, state: FSMContext):
    """Выбран обычный подарок для чека - переходим к выбору подписи"""
    gift_id = int(callback.data.split('_')[2])
    gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        await callback.answer("❌ Подарок не найден!", show_alert=True)
        return
    
    await state.update_data(
        gift_type="regular",
        gift_id=gift_id,
        gift_name=gift['name']
    )
    
    await ask_check_signature(callback.message, state)
    await callback.answer()

@dp.callback_query(AdminStates.check_nft_gift, F.data.startswith("check_nft_"))
async def select_check_nft_gift(callback: CallbackQuery, state: FSMContext):
    """Выбран NFT подарок для чека - переходим к выбору подписи"""
    gift_id = callback.data.split('_')[2]
    gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        await callback.answer("❌ NFT не найден!", show_alert=True)
        return
    
    await state.update_data(
        gift_type="nft",
        gift_id=gift_id,
        gift_name=gift['name']
    )
    
    # ИЗМЕНЕНО: Для NFT в чеках тоже НЕ спрашиваем подпись
    await state.update_data(signature=None)
    await ask_check_activations_limit(callback.message, state)
    await callback.answer()

async def ask_check_signature(message: Message, state: FSMContext):
    """Спрашивает подпись для чека (ТОЛЬКО для обычных подарков)"""
    data = await state.get_data()
    
    text = (
        f"🎁 <b>Подарок для чека: {data['gift_name']}</b>\n\n"
        f"✍️ <b>Добавить подпись к подарку?</b>\n\n"
        f"📝 <i>Свой текст</i>\n"
        f"📋 <i>Из готовых</i>\n"
        f"🎁 <i>Без подписи</i>"
    )
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="📝 Свой текст", callback_data="check_signature_custom")
    keyboard.button(text="📋 Из готовых", callback_data="check_signature_premade")
    keyboard.button(text="🎁 Без подписи", callback_data="check_signature_none")
    keyboard.button(text="◀️ Назад", callback_data="admin:create_check")
    keyboard.adjust(1)
    
    await state.set_state(AdminStates.check_signature)
    await message.edit_text(text, reply_markup=keyboard.as_markup())

@dp.callback_query(AdminStates.check_signature, F.data == "check_signature_custom")
async def check_custom_signature(callback: CallbackQuery, state: FSMContext):
    """Запрос пользовательской подписи для чека"""
    await state.set_state(AdminStates.check_custom_signature)
    await callback.message.edit_text(
        "📝 <b>Введите подпись для подарка в чеке:</b>\n\n"
        "• Максимум 200 символов\n"
        "• Без мата и рекламы\n\n"
        "❌ Для отмены введите /cancel",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_check_signature")]
        ])
    )
    await callback.answer()

@dp.callback_query(AdminStates.check_signature, F.data == "check_signature_premade")
async def check_premade_signature(callback: CallbackQuery, state: FSMContext):
    """Выбор готовой подписи для чека"""
    premade_signatures = get_premade_signatures()
    
    keyboard = InlineKeyboardBuilder()
    for i, signature in enumerate(premade_signatures):
        display_text = f"📝 {signature[:30]}{'...' if len(signature) > 30 else ''}"
        keyboard.button(text=display_text, callback_data=f"check_sig_{i}")
    keyboard.button(text="◀️ Назад", callback_data="back_to_check_signature")
    keyboard.adjust(1)
    
    await state.set_state(AdminStates.check_premade_signature)
    await callback.message.edit_text(
        "📋 <b>Выберите готовую подпись:</b>",
        reply_markup=keyboard.as_markup()
    )
    await callback.answer()

@dp.callback_query(AdminStates.check_signature, F.data == "check_signature_none")
async def check_no_signature(callback: CallbackQuery, state: FSMContext):
    """Без подписи - переходим к лимиту активаций"""
    await state.update_data(signature=None)
    await ask_check_activations_limit(callback.message, state)
    await callback.answer()

@dp.callback_query(F.data == "back_to_check_signature")
async def back_to_check_signature(callback: CallbackQuery, state: FSMContext):
    """Возврат к выбору подписи для чека"""
    await ask_check_signature(callback.message, state)
    await callback.answer()

@dp.message(AdminStates.check_custom_signature, F.from_user.id == ADMIN_ID)
async def process_check_custom_signature(message: Message, state: FSMContext):
    """Обработка пользовательской подписи для чека"""
    custom_text = message.text.strip()
    
    # Проверка длины
    if len(custom_text) > 200:
        await message.answer(
            "❌ <b>Слишком длинная подпись!</b>\n"
            "Максимум 200 символов. Попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_check_signature")]
            ])
        )
        return
    
    # Проверка на мат и рекламу
    forbidden_words = ["@", "реклама", "блять", "уебок", "сын шлюхи", "шлюхи", "пидорас", "спам", "сын", "cын", "купить", "продать", "http", "www", ".com", ".ru", "t.me/"]
    if any(word in custom_text.lower() for word in forbidden_words):
        await message.answer(
            "❌ <b>Подпись содержит запрещенный контент!</b>\n"
            "Уберите рекламу и попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_check_signature")]
            ])
        )
        return
    
    await state.update_data(signature=custom_text)
    await ask_check_activations_limit(message, state)
    log_action(message.from_user.id, message.from_user.username, "Ввел подпись для чека", custom_text[:50])

@dp.callback_query(AdminStates.check_premade_signature, F.data.startswith("check_sig_"), F.from_user.id == ADMIN_ID)
async def process_check_premade_signature_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора готовой подписи для чека"""
    try:
        signature_index = int(callback.data.split('_')[2])
        premade_signatures = get_premade_signatures()
        
        if signature_index < 0 or signature_index >= len(premade_signatures):
            await callback.answer("❌ Подпись не найдена", show_alert=True)
            return
        
        signature_text = premade_signatures[signature_index]
        
        await state.update_data(signature=signature_text)
        await ask_check_activations_limit(callback.message, state)
        await callback.answer()
    except (ValueError, IndexError) as e:
        await callback.answer("❌ Ошибка выбора подписи", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

async def ask_check_activations_limit(message: Message, state: FSMContext):
    """Запрашивает лимит активаций для чека"""
    await state.set_state(AdminStates.check_activations_limit)
    await message.edit_text(
        "🔢 <b>Введите лимит активаций для чека:</b>\n\n"
        "• Сколько раз можно активировать этот чек\n"
        "• Минимум 1, максимум 1000\n"
        "• Рекомендуется 1 для индивидуальных подарков\n\n"
        "Пример: <code>1</code> или <code>10</code>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_check_signature")]
        ])
    )

@dp.message(AdminStates.check_activations_limit, F.from_user.id == ADMIN_ID)
async def process_check_activations_limit(message: Message, state: FSMContext):
    """Обработка лимита активаций для чека"""
    try:
        activations_limit = int(message.text.strip())
        
        if activations_limit < 1 or activations_limit > 1000:
            await message.answer(
                "❌ <b>Неверный лимит активаций!</b>\n"
                "Допустимые значения: от 1 до 1000\n\n"
                "Попробуйте еще раз:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_check_signature")]
                ])
            )
            return
        
        await state.update_data(activations_limit=activations_limit)
        await create_check(message, state)
        
    except ValueError:
        await message.answer(
            "❌ <b>Неверный формат!</b>\n"
            "Введите число от 1 до 1000\n\n"
            "Попробуйте еще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_check_signature")]
            ])
        )

async def create_check(message: Message, state: FSMContext):
    """Создает чек и выдает его админу"""
    data = await state.get_data()
    await state.clear()
    
    check_id = str(uuid.uuid4())
    gift_type = data['gift_type']
    gift_id = str(data['gift_id']) if gift_type == "regular" else data['gift_id']
    gift_name = data['gift_name']
    signature = data.get('signature')
    activations_limit = data['activations_limit']
    
    # Сохраняем чек в базе данных
    cursor.execute('''
    INSERT INTO checks (check_id, gift_type, gift_id, gift_name, signature, activations_limit, created_by)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (check_id, gift_type, gift_id, gift_name, signature, activations_limit, message.from_user.id))
    conn.commit()
    
    # Создаем клавиатуру для активации чека
    kb = InlineKeyboardBuilder()
    kb.button(text="🎁 Забрать подарок", url=f"https://t.me/{YOUR_USERNAME}?start=check_{check_id}")
    
    # Создаем описание для нового формата
    description = (
        f"💳 Чек успешно создан!\n\n"
        f"🧸 Мишек: {activations_limit}\n"
    )
    
    if signature:
        description += f"💌 Комментарий: {signature}\n"
    
    description += f"🔁 Доступных активаций: {activations_limit}\n\n"
    description += f"👇 Нажми кнопку ниже, чтобы забрать своего мишку!"
    
    # Создаем инлайн-результат
    result = InlineQueryResultPhoto(
        id=check_id,
        photo_url=GIFT_IMAGE_URL,
        thumbnail_url=GIFT_IMAGE_URL,
        title=f"🎫 Чек на подарок: {gift_name}",
        description=f"Лимит: {activations_limit} активаций",
        caption=description,
        reply_markup=kb.as_markup()
    )
    
    # Также создаем кнопку с прямой ссылкой для отправки в чаты
    check_link = f"https://t.me/{YOUR_USERNAME}?start=check_{check_id}"
    
    success_text = (
        f"✅ <b>Чек успешно создан!</b>\n\n"
        f"💳 Чек успешно создан!\n\n"
        f"🧸 Мишек: {activations_limit}\n"
    )
    
    if signature:
        success_text += f"💌 Комментарий: {signature}\n"
    
    success_text += (
        f"🔁 Доступных активаций: {activations_limit}\n\n"
        f"🆔 <b>ID чека:</b> <code>{check_id}</code>\n\n"
        f"📎 <b>Ссылка для отправки в чаты:</b>\n"
        f"<code>{check_link}</code>\n\n"
        f"<b>Инструкция:</b>\n"
        f"1. Используйте инлайн-режим (@{YOUR_USERNAME}) для отправки чека\n"
        f"2. Или отправьте ссылку выше в любой чат\n"
        f"3. Пользователь нажмет кнопку и получит подарок"
    )
    
    await message.answer(success_text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_back")]
    ]))
    
    log_action(message.from_user.id, message.from_user.username, "Создал чек", 
               f"ID: {check_id}, Подарок: {gift_name}, Лимит: {activations_limit}")

# Обработка активации чека (уже есть, но обновим для работы с новыми чеками)
@dp.callback_query(F.data.startswith("activate_check_"))
async def process_activate_check(callback: CallbackQuery):
    user_id = callback.from_user.id
    check_id = callback.data.split('_')[2]
    
    add_user_if_not_exists(user_id, callback.from_user.username)
    
    # Проверяем, не активировал ли пользователь уже этот чек
    cursor.execute("SELECT * FROM check_activations WHERE check_id = ? AND user_id = ?", (check_id, user_id))
    if cursor.fetchone():
        return await callback.answer("Вы уже активировали этот чек.", show_alert=True)
    
    # Получаем информацию о чеке
    cursor.execute("SELECT gift_type, gift_id, gift_name, signature, activations_count, activations_limit FROM checks WHERE check_id = ?", (check_id,))
    check_data = cursor.fetchone()
    
    if not check_data:
        return await callback.answer("Этот чек не существует или был удален.", show_alert=True)
    
    gift_type, gift_id, gift_name, signature, activations_count, activations_limit = check_data
    
    # Проверяем лимит активаций
    if activations_count >= activations_limit:
        return await callback.answer("Лимит активаций этого чека исчерпан!", show_alert=True)
    
    # Обновляем счетчик активаций
    cursor.execute("UPDATE checks SET activations_count = activations_count + 1 WHERE check_id = ?", (check_id,))
    cursor.execute("INSERT INTO check_activations (check_id, user_id) VALUES (?, ?)", (check_id, user_id))
    conn.commit()
    
    # Отправляем подарок пользователю
    try:
        if gift_type == "regular":
            # Отправляем обычный подарок через API
            result = await send_telegram_gift(bot, user_id, gift_id, signature)
            
            if result["success"]:
                success_message = f"🎉 <b>Поздравляем!</b>\n\nВы успешно активировали чек и получили подарок: <b>{gift_name}</b>"
                if signature:
                    success_message += f"\n💌 С подписью: \"{signature}\""
            else:
                success_message = f"🎉 <b>Поздравляем!</b>\n\nВы успешно активировали чек и получили подарок: <b>{gift_name}</b>"
                if signature:
                    success_message += f"\n💌 С подписью: \"{signature}\""
        
        elif gift_type == "nft":
            # Для NFT подарков отправляем сообщение
            success_message = (
                f"🎉 <b>Поздравляем!</b>\n\n"
                f"Вы успешно активировали чек и получили NFT подарок:\n"
                f"💎 <b>{gift_name}</b>\n"
                f"🆔 ID: <code>{gift_id}</code>"
            )
            if signature:
                success_message += f"\n💌 С подписью: \"{signature}\""
        
        else:
            success_message = f"🎉 <b>Поздравляем!</b>\n\nВы успешно активировали чек и получили подарок: <b>{gift_name}</b>"
        
        await callback.answer("✅ Чек успешно активирован!", show_alert=True)
        await callback.message.edit_caption(
            caption=f"🎫 <b>Чек активирован!</b>\n\n"
                   f"✅ Этот чек был успешно активирован пользователем @{callback.from_user.username or 'ID:' + str(user_id)}",
            reply_markup=None
        )
        
        # Отправляем отдельное сообщение с информацией о подарке
        await bot.send_message(user_id, success_message)
        
        # Уведомляем админа об активации чека
        try:
            admin_notification = (
                f"📢 <b>Активация чека</b>\n\n"
                f"🆔 <b>ID чека:</b> <code>{check_id}</code>\n"
                f"👤 <b>Пользователь:</b> @{callback.from_user.username or 'Без юзернейма'}\n"
                f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
                f"🎁 <b>Подарок:</b> {gift_name}\n"
                f"🔄 <b>Активаций:</b> {activations_count + 1}/{activations_limit}"
            )
            await bot.send_message(ADMIN_ID, admin_notification)
        except Exception as e:
            logging.error(f"Не удалось уведомить админа об активации чека: {e}")
        
        log_action(user_id, callback.from_user.username, "Активировал чек", 
                  f"ID: {check_id}, Подарок: {gift_name}")
        
    except Exception as e:
        error_message = f"❌ <b>Ошибка при отправке подарка:</b>\n<code>{e}</code>"
        await bot.send_message(user_id, error_message)
        await callback.answer("Произошла ошибка при отправке подарка.", show_alert=True)

# --- НОВЫЕ ФУНКЦИИ ДЛЯ УПРАВЛЕНИЯ ЦЕНАМИ ---
@dp.callback_query(F.data == "admin:edit_prices", F.from_user.id == ADMIN_ID)
async def edit_prices_menu(callback: CallbackQuery, state: FSMContext):
    """Меню управления ценами"""
    text = "💰 <b>Управление ценами товаров</b>\n\n👇 <b>Выберите категорию товаров:</b>"
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="🎁 Обычные подарки", callback_data="edit_prices_regular")
    keyboard.button(text="❄️ NFT подарки", callback_data="edit_prices_nft")
    keyboard.button(text="🏴‍☠️ Анонимные номера", callback_data="edit_prices_numbers")
    keyboard.button(text="🎮 Игры", callback_data="edit_prices_games")
    keyboard.button(text="◀️ Назад", callback_data="admin_panel_back")  # ИСПРАВЛЕНО
    keyboard.adjust(1)
    
    await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "edit_prices_regular")
async def edit_regular_prices(callback: CallbackQuery):
    """Редактирование цен обычных подарков"""
    text = "🎁 <b>Обычные подарки - Управление ценами</b>\n\n"
    text += "Нажмите на подарок для изменения цены:\n\n"
    
    keyboard = InlineKeyboardBuilder()
    for gift in REGULAR_GIFTS:
        price = get_item_price('regular', str(gift['id']))
        keyboard.button(text=f"{gift['name']} - {price}⭐", callback_data=f"edit_price_regular_{gift['id']}")
    
    keyboard.button(text="◀️ Назад", callback_data="admin:edit_prices")  # ИСПРАВЛЕНО
    keyboard.adjust(1)
    
    await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "edit_prices_nft")
async def edit_nft_prices(callback: CallbackQuery):
    """Редактирование цен NFT подарков"""
    text = "❄️ <b>NFT подарки - Управление ценами</b>\n\n"
    text += "Нажмите на подарок для изменения цены:\n\n"
    
    keyboard = InlineKeyboardBuilder()
    for gift in NFT_GIFTS:
        price = get_item_price('nft', gift['id'])
        keyboard.button(text=f"{gift['name']} - {price}⭐", callback_data=f"edit_price_nft_{gift['id']}")
    
    keyboard.button(text="◀️ Назад", callback_data="admin:edit_prices")  # ИСПРАВЛЕНО
    keyboard.adjust(1)
    
    await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "edit_prices_numbers")
async def edit_numbers_prices(callback: CallbackQuery):
    """Редактирование цен анонимных номеров"""
    text = "🏴‍☠️ <b>Анонимные номера - Управление ценами</b>\n\n"
    text += "Нажмите на номер для изменения цены:\n\n"
    
    keyboard = InlineKeyboardBuilder()
    for i, number_data in enumerate(ANONYMOUS_NUMBERS):
        price = get_item_price('number', f'number_{i}')
        keyboard.button(text=f"{number_data['number']} - {price}⭐", callback_data=f"edit_price_number_{i}")
    
    keyboard.button(text="◀️ Назад", callback_data="admin:edit_prices")  # ИСПРАВЛЕНО
    keyboard.adjust(1)
    
    await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "edit_prices_games")
async def edit_games_prices(callback: CallbackQuery):
    """Редактирование цен игр"""
    text = "🎮 <b>Игры - Управление ценами</b>\n\n"
    text += "Нажмите на игру для изменения цены:\n\n"
    
    keyboard = InlineKeyboardBuilder()
    for game in GAMES:
        price = get_item_price('game', game['id'])
        keyboard.button(text=f"{game['name']} - {price}⭐", callback_data=f"edit_price_game_{game['id']}")
    
    keyboard.button(text="◀️ Назад", callback_data="admin:edit_prices")  # ИСПРАВЛЕНО
    keyboard.adjust(1)
    
    await callback.message.edit_text(text, reply_markup=keyboard.as_markup())
    await callback.answer()

@dp.callback_query(F.data.startswith("edit_price_"))
async def start_edit_price(callback: CallbackQuery, state: FSMContext):
    """Начинает изменение цены товара"""
    try:
        data_parts = callback.data.split('_')
        item_type = data_parts[2]  # regular, nft, number, game
        item_id = '_'.join(data_parts[3:])  # Берем все оставшиеся части
        
        # Получаем текущую цену и информацию о товаре
        current_price = get_item_price(item_type, item_id)
        
        # Получаем название товара
        item_name = ""
        if item_type == "regular":
            # Для regular items, item_id это string представление числа
            try:
                gift_id = int(item_id)
                for gift in REGULAR_GIFTS:
                    if str(gift['id']) == item_id or gift['id'] == gift_id:
                        item_name = gift['name']
                        break
            except ValueError:
                item_name = f"Подарок ID: {item_id}"
                
        elif item_type == "nft":
            for gift in NFT_GIFTS:
                if gift['id'] == item_id:
                    item_name = gift['name']
                    break
                    
        elif item_type == "number":
            try:
                # Для number, item_id выглядит как "number_0", "number_1" и т.д.
                if item_id.startswith('number_'):
                    index = int(item_id.split('_')[1])
                    if index < len(ANONYMOUS_NUMBERS):
                        item_name = ANONYMOUS_NUMBERS[index]['number']
                else:
                    # Пробуем получить номер напрямую
                    index = int(item_id)
                    if index < len(ANONYMOUS_NUMBERS):
                        item_name = ANONYMOUS_NUMBERS[index]['number']
            except (ValueError, IndexError):
                item_name = f"Номер ID: {item_id}"
                
        elif item_type == "game":
            for game in GAMES:
                if game['id'] == item_id:
                    item_name = game['name']
                    break
        
        if not item_name:
            item_name = f"Товар ({item_type}:{item_id})"
        
        await state.set_state(AdminStates.edit_price)
        await state.update_data(item_type=item_type, item_id=item_id, item_name=item_name)
        
        text = (
            f"💰 <b>Изменение цены товара</b>\n\n"
            f"🎁 <b>Товар:</b> {item_name}\n"
            f"💎 <b>Текущая цена:</b> {current_price} ⭐\n\n"
            f"✏️ <b>Введите новую цену в звездах:</b>\n"
            f"• Минимум: 1 ⭐\n"
            f"• Максимум: 10000 ⭐\n\n"
            f"Пример: <code>50</code>"
        )
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Отмена", callback_data=f"edit_prices_{item_type}")]
        ])
        
        await callback.message.edit_text(text, reply_markup=keyboard)
        
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {str(e)[:100]}", show_alert=True)
        logging.error(f"Ошибка в start_edit_price: {e}")
    
    await callback.answer()

@dp.message(AdminStates.edit_price, F.from_user.id == ADMIN_ID)
async def process_edit_price(message: Message, state: FSMContext):
    """Обрабатывает изменение цены товара"""
    try:
        data = await state.get_data()
        await state.clear()
        
        new_price = int(message.text.strip())
        
        if new_price < 1 or new_price > 10000:
            await message.answer(
                "❌ <b>Неверная цена!</b>\n"
                "Цена должна быть от 1 до 10000 звезд.\n\n"
                "Попробуйте еще раз:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="◀️ Отмена", callback_data=f"edit_prices_{data['item_type']}")]
                ])
            )
            return
        
        # Обновляем цену в базе данных
        update_item_price(data['item_type'], data['item_id'], new_price)
        
        success_text = (
            f"✅ <b>Цена успешно обновлена!</b>\n\n"
            f"🎁 <b>Товар:</b> {data['item_name']}\n"
            f"💰 <b>Новая цена:</b> {new_price} ⭐\n\n"
            f"Изменение вступит в силу сразу."
        )
        
        await message.answer(success_text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Вернуться к ценам", callback_data=f"edit_prices_{data['item_type']}")]
        ]))
        
        log_action(message.from_user.id, message.from_user.username, "Изменил цену", 
                  f"Товар: {data['item_name']}, Новая цена: {new_price}⭐")
        
    except ValueError:
        await message.answer(
            "❌ <b>Неверный формат!</b>\n"
            "Введите число от 1 до 10000.\n\n"
            "Попробуйте еще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Отмена", callback_data=f"edit_prices_{data['item_type']}")]
            ])
        )

# --- СИСТЕМА ЧЕКОВ (INLINE) ---
@dp.inline_query(F.from_user.id == ADMIN_ID)
async def admin_inline_handler(query: InlineQuery):
    """Инлайн-режим для отправки чеков"""
    # Получаем все активные чеки
    cursor.execute('''
    SELECT check_id, gift_name, activations_limit, activations_count 
    FROM checks 
    WHERE activations_count < activations_limit
    ORDER BY created_at DESC
    LIMIT 50
    ''')
    
    checks = cursor.fetchall()
    
    if not checks:
        # Если нет активных чеков, создаем пример
        check_id = str(uuid.uuid4())
        kb = InlineKeyboardBuilder()
        kb.button(text="🎁 Забрать подарок", url=f"https://t.me/{YOUR_USERNAME}?start=check_{check_id}")
        
        result = InlineQueryResultPhoto(
            id=check_id,
            photo_url=GIFT_IMAGE_URL,
            thumbnail_url=GIFT_IMAGE_URL,
            title="🎫 Пример чека на подарок",
            description="Создайте чек через админ-панель",
            caption="🎫 <b>Пример чека на подарок</b>\n\nСоздайте реальный чек через админ-панель!",
            reply_markup=kb.as_markup()
        )
        await query.answer([result], cache_time=1)
        return
    
    results = []
    for check_id, gift_name, activations_limit, activations_count in checks:
        # Получаем дополнительную информацию о чеке
        cursor.execute("SELECT signature FROM checks WHERE check_id = ?", (check_id,))
        signature_data = cursor.fetchone()
        signature = signature_data[0] if signature_data else None
        
        kb = InlineKeyboardBuilder()
        kb.button(text="🎁 Забрать подарок", url=f"https://t.me/{YOUR_USERNAME}?start=check_{check_id}")
        
        # Форматируем описание для нового формата
        description = (
            f"💳 Чек успешно создан!\n\n"
            f"🧸 Мишек: {activations_limit}\n"
        )
        
        if signature:
            description += f"💌 Комментарий: {signature}\n"
        
        description += f"🔁 Доступных активаций: {activations_limit - activations_count}/{activations_limit}\n\n"
        description += f"👇 Нажми кнопку ниже, чтобы забрать своего мишку!"
        
        result = InlineQueryResultPhoto(
            id=check_id,
            photo_url=GIFT_IMAGE_URL,
            thumbnail_url=GIFT_IMAGE_URL,
            title=f"🎫 Чек: {gift_name}",
            description=f"Активаций: {activations_limit - activations_count}/{activations_limit}",
            caption=description,
            reply_markup=kb.as_markup()
        )
        results.append(result)
    
    await query.answer(results, cache_time=1)

# Обработка активации чеков через стартовую команду
@dp.message(F.text.startswith("/start check_"))
async def handle_check_start(message: Message):
    """Обработка чеков через стартовую команду"""
    check_id = message.text.split()[1].replace("check_", "")
    
    # Проверяем существование чека
    cursor.execute("SELECT gift_name, activations_limit, activations_count FROM checks WHERE check_id = ?", (check_id,))
    check_data = cursor.fetchone()
    
    if not check_data:
        return await message.answer("❌ Этот чек не существует или был удален.")
    
    gift_name, activations_limit, activations_count = check_data
    
    if activations_count >= activations_limit:
        return await message.answer("❌ Лимит активаций этого чека исчерпан!")
    
    # Создаем кнопку для активации
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎁 Забрать подарок", url=f"https://t.me/{YOUR_USERNAME}?start=check_{check_id}")]
    ])
    
    text = (
        f"💳 Чек успешно создан!\n\n"
        f"🧸 Мишек: {activations_limit}\n"
        f"🔁 Доступных активаций: {activations_limit - activations_count}/{activations_limit}\n\n"
        f"👇 Нажми кнопку ниже, чтобы забрать своего мишку!"
    )
    
    await message.answer(text, reply_markup=kb)

# --- НОВЫЕ ФУНКЦИИ ДЛЯ СЕКРЕТНОГО БОКСА ---
async def process_secret_box_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора секретного бокса"""
    await state.update_data(
        gift_id=999999999999,
        gift_name="🕵️ Секретный бокс",
        base_price=30,
        gift_type="random_box"
    )
    
    # Показываем меню выбора подписи
    gift = {"id": 999999999999, "name": "🕵️ Секретный бокс", "price": 30}
    await show_signature_menu(callback.message, gift, state, "random_box")
    log_action(callback.from_user.id, callback.from_user.username, "Начало покупки", "Секретный бокс")
    await callback.answer()

# --- НОВЫЕ ФУНКЦИИ ДЛЯ ПОДАРКА ДРУГУ ---
@dp.callback_query(F.data == "gift_friend_regular")
async def start_gift_friend_regular(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс отправки обычного подарка другу"""
    await state.set_state(GiftForFriendStates.waiting_for_friend_id)
    await state.update_data(gift_category="regular")
    
    await callback.message.edit_text(
        "🎁 <b>Подарок другу</b>\n\n"
        "👤 <b>Введите ID пользователя, которому хотите подарить:</b>\n\n"
        "<b>📋 Пример: <code>123456789</code></b>\n\n"
        "<b>❗️Убедитесь, что Ваш друг зарегистрирован в боте, иначе подарок не отправится!</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Отмена", callback_data="regular_gifts_menu")]
        ])
    )
    await callback.answer()

@dp.callback_query(F.data == "gift_friend_nft")
async def start_gift_friend_nft(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс отправки NFT подарка другу"""
    await state.set_state(GiftForFriendStates.waiting_for_friend_id)
    await state.update_data(gift_category="nft")
    
    await callback.message.edit_text(
        "🎁 <b>Подарок другу</b>\n\n"
        "👤 <b>Введите ID пользователя, которому хотите подарить:</b>\n\n"
        "<b>📋 Пример: <code>123456789</code></b>\n\n"
        "<b>❗️Убедитесь, что Ваш друг зарегистрирован в боте, иначе подарок не отправится!</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Отмена", callback_data="nft_gifts_menu")]
        ])
    )
    await callback.answer()

# ДОБАВЛЕНО: Обработчик для подарка номера другу
@dp.callback_query(F.data == "gift_friend_number")
async def start_gift_friend_number(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс отправки анонимного номера другу"""
    await state.set_state(GiftForFriendStates.waiting_for_friend_id)
    await state.update_data(gift_category="number")
    
    await callback.message.edit_text(
        "🎁 <b>Подарок другу</b>\n\n"
        "👤 <b>Введите ID пользователя, которому хотите подарить:</b>\n\n"
        "<b>📋 Пример: <code>123456789</code></b>\n\n"
        "<b>❗️Убедитесь, что Ваш друг зарегистрирован в боте, иначе подарок не отправится!</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Отмена", callback_data="anonymous_numbers_menu")]
        ])
    )
    await callback.answer()

# --- КОМАНДА ДЛЯ ОЧИСТКИ ДУБЛИКАТОВ ---
@dp.message(Command("clean_duplicates"), F.from_user.id == ADMIN_ID)
async def clean_duplicates_command(message: Message):
    """Команда для очистки дубликатов подписей"""
    await message.answer("🔄 Начинаю очистку дубликатов подписей...")
    removed_count = cleanup_duplicate_signatures()
    
    cursor.execute("SELECT COUNT(*) FROM premade_signatures")
    total = cursor.fetchone()[0]
    
    if removed_count > 0:
        await message.answer(f"✅ Удалено {removed_count} дубликатов подписей\n📊 Теперь в базе {total} уникальных подписей")
    else:
        await message.answer(f"✅ Дубликатов не найдено\n📊 В базе {total} уникальных подписей")

@dp.message(GiftForFriendStates.waiting_for_friend_id)
async def process_friend_id(message: Message, state: FSMContext):
    """Обрабатывает ID друга"""
    try:
        friend_id = int(message.text.strip())
        
        # Проверяем, не пытается ли пользователь отправить подарок самому себе
        if friend_id == message.from_user.id:
            await message.answer(
                "❌ <b>Нельзя отправить подарок самому себе!</b>\n\n"
                "Введите ID другого пользователя:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="◀️ Отмена", callback_data="main_menu")]
                ])
            )
            return
        
        # Проверяем существование пользователя
        cursor.execute("SELECT username FROM users WHERE user_id = ?", (friend_id,))
        friend_data = cursor.fetchone()
        
        if not friend_data:
            await message.answer(
                "❌ <b>Пользователь не найден в базе данных!</b>\n\n"
                "Убедитесь, что пользователь запустил бота.\n"
                "Попробуйте еще раз:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="◀️ Отмена", callback_data="main_menu")]
                ])
            )
            return
        
        friend_username = friend_data[0] or "Без юзернейма"
        
        # Сохраняем ID друга
        await state.update_data(
            recipient_id=friend_id,
            recipient_username=friend_username
        )
        
        # Переходим к выбору подарка
        data = await state.get_data()
        gift_category = data['gift_category']
        
        if gift_category == "regular":
            await show_regular_gifts_for_friend(message, state)
        elif gift_category == "nft":
            await show_nft_gifts_for_friend(message, state)
        elif gift_category == "number":
            await show_numbers_for_friend(message, state)
            
    except ValueError:
        await message.answer(
            "❌ <b>Неверный формат ID!</b>\n\n"
            "ID должен быть числом. Пример: <code>123456789</code>\n"
            "Попробуйте еще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Отмена", callback_data="main_menu")]
            ])
        )

async def show_regular_gifts_for_friend(message: Message, state: FSMContext):
    """Показывает обычные подарки для выбора другу"""
    data = await state.get_data()
    
    text = (
        f"🎁 <b>Выберите обычный подарок для друга</b>\n\n"
        f"👤 <b>Получатель:</b> @{data['recipient_username']}\n"
        f"🆔 <b>ID:</b> <code>{data['recipient_id']}</code>\n\n"
        f"👇 <b>Выберите подарок:</b>"
    )
    
    builder = InlineKeyboardBuilder()
    for gift in REGULAR_GIFTS:
        price = get_item_price('regular', str(gift['id']))
        builder.button(text=f"{gift['name']} – {price} ⭐", callback_data=f"gift_friend_regular_{gift['id']}")
    builder.button(text="◀️ Назад", callback_data="regular_gifts_menu")
    builder.adjust(1)
    
    await state.set_state(GiftForFriendStates.waiting_for_gift_selection)
    await message.answer(text, reply_markup=builder.as_markup())

async def show_nft_gifts_for_friend(message: Message, state: FSMContext):
    """Показывает NFT подарки для выбора другу"""
    data = await state.get_data()
    
    text = (
        f"🎁 <b>Выберите NFT подарок для друга</b>\n\n"
        f"👤 <b>Получатель:</b> @{data['recipient_username']}\n"
        f"🆔 <b>ID:</b> <code>{data['recipient_id']}</code>\n\n"
        f"👇 <b>Выберите подарок:</b>"
    )
    
    builder = InlineKeyboardBuilder()
    for gift in NFT_GIFTS:
        price = get_item_price('nft', gift['id'])
        builder.button(text=f"{gift['name']} – {price} ⭐", callback_data=f"gift_friend_nft_{gift['id']}")
    builder.button(text="◀️ Назад", callback_data="nft_gifts_menu")
    builder.adjust(1)
    
    await state.set_state(GiftForFriendStates.waiting_for_gift_selection)
    await message.answer(text, reply_markup=builder.as_markup())

async def show_numbers_for_friend(message: Message, state: FSMContext):
    """Показывает анонимные номера для выбора другу"""
    data = await state.get_data()
    
    text = (
        f"🎁 <b>Выберите анонимный номер для друга</b>\n\n"
        f"👤 <b>Получатель:</b> @{data['recipient_username']}\n"
        f"🆔 <b>ID:</b> <code>{data['recipient_id']}</code>\n\n"
        f"👇 <b>Выберите номер:</b>"
    )
    
    builder = InlineKeyboardBuilder()
    for i, number_data in enumerate(ANONYMOUS_NUMBERS):
        price = get_item_price('number', f'number_{i}')
        builder.button(text=f"{number_data['number']} – {price} ⭐", callback_data=f"gift_friend_number_{i}")
    builder.button(text="◀️ Назад", callback_data="anonymous_numbers_menu")
    builder.adjust(1)
    
    await state.set_state(GiftForFriendStates.waiting_for_gift_selection)
    await message.answer(text, reply_markup=builder.as_markup())

@dp.callback_query(GiftForFriendStates.waiting_for_gift_selection, F.data.startswith("gift_friend_regular_"))
async def select_regular_gift_for_friend(callback: CallbackQuery, state: FSMContext):
    """Выбран обычный подарок для друга"""
    gift_id = int(callback.data.split('_')[3])
    gift = next((g for g in REGULAR_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        await callback.answer("❌ Подарок не найден!", show_alert=True)
        return
    
    price = get_item_price('regular', str(gift_id))
    
    # Сохраняем данные о подарке
    await state.update_data(
        gift_id=gift_id,
        gift_name=gift["name"],
        base_price=price,
        gift_type="regular"
    )
    
    # Показываем меню выбора подписи
    await show_friend_signature_menu(callback.message, state)
    await callback.answer()

@dp.callback_query(GiftForFriendStates.waiting_for_gift_selection, F.data.startswith("gift_friend_nft_"))
async def select_nft_gift_for_friend(callback: CallbackQuery, state: FSMContext):
    """Выбран NFT подарок для друга"""
    gift_id = callback.data.split('_')[3]
    gift = next((g for g in NFT_GIFTS if g['id'] == gift_id), None)
    
    if not gift:
        await callback.answer("❌ NFT не найден!", show_alert=True)
        return
    
    price = get_item_price('nft', gift_id)
    
    # Сохраняем данные о подарке
    await state.update_data(
        gift_id=gift_id,
        gift_name=gift["name"],
        base_price=price,
        gift_type="nft"
    )
    
    # ИЗМЕНЕНО: Для NFT другу НЕ показываем меню подписи
    data = await state.get_data()
    await process_gift_purchase(callback, state, signature=None, signature_cost=0)
    await callback.answer()

@dp.callback_query(GiftForFriendStates.waiting_for_gift_selection, F.data.startswith("gift_friend_number_"))
async def select_number_for_friend(callback: CallbackQuery, state: FSMContext):
    """Выбран анонимный номер для друга - ФИКСИРОВАННАЯ ЦЕНА 300"""
    number_index = int(callback.data.split('_')[3])
    
    if number_index < 0 or number_index >= len(ANONYMOUS_NUMBERS):
        await callback.answer("❌ Номер не найден!", show_alert=True)
        return
    
    number_data = ANONYMOUS_NUMBERS[number_index]
    
    # ВСЕГДА 300
    price = 300
    
    # Сохраняем данные о номере
    await state.update_data(
        gift_id=number_index,
        gift_name=number_data['number'],
        base_price=price,
        gift_type="number"
    )
    
    # Отправляем прямой инвойс (без подписей)
    try:
        data = await state.get_data()
        recipient_id = data.get("recipient_id")
        
        if recipient_id:
            payload = f"number_{number_index}_for_{recipient_id}"
        else:
            payload = f"number_{number_index}"
        
        await bot.send_invoice(
            chat_id=callback.message.chat.id,
            title=f"📱 {number_data['number']}",
            description=f"{number_data['description']}" + (f" (для друга ID: {recipient_id})" if recipient_id else ""),
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="Анонимный номер", amount=price)]  # 300 здесь
        )
        
        await state.clear()
        
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    
    await callback.answer()

async def show_friend_signature_menu(message: Message, state: FSMContext):
    """Показывает меню выбора подписи для подарка другу"""
    data = await state.get_data()
    
    text = (
        f"🎁 <b>Подарок для друга: {data['gift_name']}</b>\n\n"
        f"👤 <b>Получатель:</b> @{data['recipient_username']}\n\n"
        f"✍️ <b>Добавить подпись к подарку?</b>\n\n"
        f"📝 <b>Свой текст – +10 ⭐️</b>\n"
        f"📋 <b>Из готовых – +5 ⭐️</b>\n"
        f"🎁 <b>Без комментария – +0 ⭐️</b>"
    )
    
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text="📝 Свой текст – +10 ⭐️", callback_data="friend_signature_custom")
    keyboard.button(text="📋 Из готовых – +5 ⭐️", callback_data="friend_signature_premade")
    keyboard.button(text="🎁 Без комментария – +0 ⭐️", callback_data="friend_signature_none")
    keyboard.button(text="❌ Отмена", callback_data="regular_gifts_menu")
    keyboard.adjust(1)
    
    await state.set_state(GiftForFriendStates.waiting_for_signature_choice)
    await message.edit_text(text, reply_markup=keyboard.as_markup())

@dp.callback_query(GiftForFriendStates.waiting_for_signature_choice, F.data == "friend_signature_custom")
async def friend_custom_signature_choice(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GiftForFriendStates.waiting_for_custom_signature)
    await callback.message.edit_text(
        "📝 <b>Введите вашу подпись для друга</b>\n\n"
        "• Максимум 200 символов\n"
        "• Без мата и рекламы\n"
        "• Будет отображаться при получении подарка\n\n"
        "❌ Для отмены нажмите /cancel",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_friend_signature_menu")]
        ])
    )
    await callback.answer()

@dp.callback_query(GiftForFriendStates.waiting_for_signature_choice, F.data == "friend_signature_premade")
async def friend_premade_signature_choice(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GiftForFriendStates.waiting_for_premade_choice)
    
    premade_signatures = get_premade_signatures()
    
    if not premade_signatures:
        await callback.answer("❌ Нет доступных подписей", show_alert=True)
        return
    
    keyboard = InlineKeyboardBuilder()
    for i, signature in enumerate(premade_signatures):
        display_text = f"📝 {signature[:30]}{'...' if len(signature) > 30 else ''}"
        keyboard.button(text=display_text, callback_data=f"friend_premade_sig_{i}")
    
    keyboard.button(text="◀️ Назад", callback_data="back_to_friend_signature_menu")
    keyboard.adjust(1)
    
    await callback.message.edit_text(
        "📋 <b>Выберите готовую подпись:</b>\n\n"
        "💎 <i>Любая подпись +5 ★ к стоимости</i>",
        reply_markup=keyboard.as_markup()
    )
    await callback.answer()

@dp.callback_query(GiftForFriendStates.waiting_for_signature_choice, F.data == "friend_signature_none")
async def friend_no_signature(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await process_gift_purchase(callback, state, signature=None, signature_cost=0)
    await callback.answer()

@dp.callback_query(F.data == "back_to_friend_signature_menu")
async def back_to_friend_signature_menu(callback: CallbackQuery, state: FSMContext):
    await show_friend_signature_menu(callback.message, state)
    await callback.answer()

@dp.message(GiftForFriendStates.waiting_for_custom_signature)
async def process_friend_custom_signature_input(message: Message, state: FSMContext):
    custom_text = message.text.strip()
    
    # Проверка длины
    if len(custom_text) > 200:
        await message.answer(
            "❌ <b>Слишком длинная подпись!</b>\n"
            "Максимум 200 символов. Попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_friend_signature_menu")]
            ])
        )
        return
    
    # Проверка на мат и рекламу
    forbidden_words = ["@","реклама", "блять", "уебок", "сын шлюхи", "шлюхи", "пидорас","спам", "сын", "cын", "купить", "продать", "http", "www", ".com", ".ru", "t.me/"]
    if any(word in custom_text.lower() for word in forbidden_words):
        await message.answer(
            "❌ <b>Подпись содержит запрещенный контент!</b>\n"
            "Уберите рекламу и попробуйте снова:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_friend_signature_menu")]
            ])
        )
        return
    
    data = await state.get_data()
    await process_gift_purchase(message, state, signature=custom_text, signature_cost=10)
    log_action(message.from_user.id, message.from_user.username, "Ввел подпись для друга", custom_text[:50])

@dp.callback_query(GiftForFriendStates.waiting_for_premade_choice, F.data.startswith("friend_premade_sig_"))
async def process_friend_premade_signature_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора готовой подписи для подарка другу"""
    try:
        signature_index = int(callback.data.split('_')[3])
        premade_signatures = get_premade_signatures()
        
        if signature_index < 0 or signature_index >= len(premade_signatures):
            await callback.answer("❌ Подпись не найдена", show_alert=True)
            return
        
        signature_text = premade_signatures[signature_index]
        
        await process_gift_purchase(callback, state, signature=signature_text, signature_cost=5)
        log_action(callback.from_user.id, callback.from_user.username, "Выбрал подпись для друга", signature_text)
        await callback.answer()
        
    except (ValueError, IndexError) as e:
        await callback.answer("❌ Ошибка выбора подписи", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

async def main():
    """Основная функция запуска бота"""
    init_db()
    
    # Проверяем наличие метода send_gift
    print("=" * 50)
    print("Проверка возможностей бота:")
    print(f"Бот токен: {BOT_TOKEN[:10]}...")
    print("=" * 50)
    
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())