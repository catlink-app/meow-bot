
import os
import sqlite3
import random
import logging
import time
import requests

from flask import Flask, request, jsonify

app = Flask(__name__)

# =====================================
# CONFIG - OFFICIAL CATROOM API
# =====================================

TOKEN = os.getenv("MEOW_API_TOKEN", "").strip()
SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

BASE_URL = f"https://cr0.ir/bot{TOKEN}"
DB_FILE = os.getenv("DB_FILE", "meow.db")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("MEOW")

MEOW_COOLDOWN = 600
BASE_REWARD = 5
LEVEL_BONUS = 2.5

# =====================================
# DATABASE
# =====================================

def db():
    conn = sqlite3.connect(DB_FILE, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            name TEXT DEFAULT '',
            points REAL DEFAULT 0,
            meows INTEGER DEFAULT 0,
            last_meow REAL DEFAULT 0,
            level INTEGER DEFAULT 1,
            fish REAL DEFAULT 0,
            hunger REAL DEFAULT 0,
            last_income REAL DEFAULT 0,
            cat_level INTEGER DEFAULT 1
        )
        """)

        c.execute("""
        CREATE TABLE IF NOT EXISTS pending (
            user_id INTEGER PRIMARY KEY,
            chat_id INTEGER,
            prompt_id INTEGER,
            game TEXT
        )
        """)

        c.execute("""
        CREATE TABLE IF NOT EXISTS rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER,
            creator INTEGER,
            game TEXT,
            stake REAL,
            status TEXT DEFAULT 'open'
        )
        """)

        c.execute("""
        CREATE TABLE IF NOT EXISTS players (
            room_id INTEGER,
            user_id INTEGER,
            name TEXT,
            stake REAL,
            PRIMARY KEY(room_id, user_id)
        )
        """)


init_db()


def get_user(user_id, name=""):
    with db() as c:
        c.execute("""
        INSERT OR IGNORE INTO users(user_id, name)
        VALUES(?, ?)
        """, (user_id, name))

        if name:
            c.execute(
                "UPDATE users SET name=? WHERE user_id=?",
                (name, user_id)
            )

        return c.execute(
            "SELECT * FROM users WHERE user_id=?",
            (user_id,)
        ).fetchone()


def change_points(user_id, amount):
    with db() as c:
        c.execute("""
        UPDATE users
        SET points = MAX(0, points + ?)
        WHERE user_id=?
        """, (round(amount, 2), user_id))


# =====================================
# CATROOM API
# =====================================

def api(method, payload=None):
    if not TOKEN:
        log.error("MEOW_API_TOKEN is missing")
        return None

    try:
        r = requests.post(
            f"{BASE_URL}/{method}",
            json=payload or {},
            timeout=20
        )

        result = r.json()

        if r.status_code != 200 or not result.get("ok"):
            log.error("Catroom API error: %s", result)
            return None

        return result

    except Exception:
        log.exception("API request failed")
        return None


def send(chat_id, text, keyboard=None, reply_to=None):
    payload = {
        "chat_id": chat_id,
        "text": text
    }

    if keyboard:
        payload["reply_markup"] = keyboard

    if reply_to:
        payload["reply_to_message_id"] = reply_to

    return api("sendMessage", payload)


def answer(callback_id, text=""):
    if callback_id:
        api("answerCallbackQuery", {
            "callback_query_id": callback_id,
            "text": text
        })


# =====================================
# MENUS
# =====================================

def main_menu():
    return {
        "inline_keyboard": [
            [
                {"text": "🎮 بازی‌ها", "callback_data": "games"},
                {"text": "🐟 ماهیگیری", "callback_data": "fish"}
            ],
            [
                {"text": "🐈 گربه من", "callback_data": "cat"},
                {"text": "💰 کیف پول", "callback_data": "wallet"}
            ],
            [
                {"text": "📈 درآمد", "callback_data": "income"},
                {"text": "⬆️ ارتقای گربه", "callback_data": "upgrade"}
            ]
        ]
    }


def game_menu():
    return {
        "inline_keyboard": [
            [
                {"text": "🎯 دارت", "callback_data": "game:dart"},
                {"text": "⚽ فوتبال", "callback_data": "game:football"}
            ],
            [
                {"text": "🎳 بولینگ", "callback_data": "game:bowling"},
                {"text": "🎰 کازینو", "callback_data": "game:casino"}
            ]
        ]
    }


GAME_NAMES = {
    "dart": "دارت",
    "football": "فوتبال",
    "bowling": "بولینگ",
    "casino": "کازینو"
}


def welcome(chat_id):
    send(
        chat_id,
        "🐈‍⬛ به دنیای Meow خوش اومدی!\n\n"
        "اینجا می‌تونی میوپوینت جمع کنی، "
        "گربه‌ات رو بزرگ کنی، ماهی بگیری و بازی کنی.\n\n"
        "برای شروع یکی از گزینه‌ها رو انتخاب کن:",
        main_menu()
    )


# =====================================
# MEOW POINTS
# =====================================

def give_meow(user_id, name, chat_id):
    u = get_user(user_id, name)
    now = time.time()

    remaining = MEOW_COOLDOWN - (now - u["last_meow"])

    if remaining > 0:
        minutes = int(remaining // 60)
        seconds = int(remaining % 60)

        send(
            chat_id,
            f"🐾 هنوز وقت میوت نرسیده!\n"
            f"⏳ {minutes} دقیقه و {seconds} ثانیه دیگه امتحان کن."
        )
        return

    level = 1 + (u["meows"] // 20)
    reward = BASE_REWARD + ((level - 1) * LEVEL_BONUS)

    with db() as c:
        c.execute("""
        UPDATE users
        SET points=points+?,
            meows=meows+1,
            last_meow=?,
            level=?
        WHERE user_id=?
        """, (reward, now, level, user_id))

    new_meows = u["meows"] + 1
    new_level = 1 + (new_meows // 20)

    text = (
        f"🐈 میــــو!\n\n"
        f"💰 پاداش: +{reward:g} میوپوینت\n"
        f"⭐ سطح: {new_level}\n"
        f"🐾 تعداد میوها: {new_meows}"
    )

    if new_level > level:
        text += "\n\n🎉 تبریک! سطح گربه‌ات افزایش پیدا کرد!"

    send(chat_id, text)


# =====================================
# WALLET AND CAT
# =====================================

RANKS = [
    "نوبک",
    "نوب",
    "گربه تازه‌کار",
    "گربه بازیگوش",
    "گربه حرفه‌ای",
    "گربه اشرافی",
    "سلطان گربه‌ها"
]


def wallet(user_id, chat_id, name):
    u = get_user(user_id, name)

    send(
        chat_id,
        f"💰 کیف پول Meow\n\n"
        f"👤 {u['name']}\n"
        f"🪙 موجودی: {u['points']:g} میوپوینت\n"
        f"⭐ سطح میو: {u['level']}\n"
        f"🐾 تعداد میو: {u['meows']}"
    )


def cat_info(user_id, chat_id, name):
    u = get_user(user_id, name)
    rank = RANKS[min(u["cat_level"] - 1, len(RANKS) - 1)]

    send(
        chat_id,
        f"🐈 گربه تو\n\n"
        f"🏅 درجه: {rank}\n"
        f"⭐ ارتقا: {u['cat_level']}\n"
        f"🍗 سیری شکم: {u['hunger']:g}/5\n"
        f"🐟 ماهی ذخیره: {u['fish']:g}\n"
        f"💰 موجودی: {u['points']:g}"
    )


# =====================================
# FISHING
# =====================================

def fishing(user_id, chat_id, name):
    u = get_user(user_id, name)

    if u["fish"] >= 10:
        send(chat_id, "🐟 ظرفیت نگهداری ماهی‌هات پر شده!")
        return

    amount = random.randint(1, 5)

    with db() as c:
        c.execute(
            "UPDATE users SET fish=fish+? WHERE user_id=?",
            (amount, user_id)
        )

    text = (
        f"🎣 ماهیگیری موفق!\n\n"
        f"🐟 اندازه ماهی: {amount}\n"
        f"📦 ماهی ذخیره‌شده: {u['fish'] + amount:g}\n"
    )

    if amount == 5:
        text += "\n🎉 ماهی طلایی! با این ماهی شکم گربه کاملاً سیر می‌شه."

    send(chat_id, text, {
        "inline_keyboard": [[
            {"text": "🍗 غذا دادن به گربه", "callback_data": "feed"}
        ]]
    })


def feed_cat(user_id, chat_id, name):
    u = get_user(user_id, name)

    if u["fish"] < 1:
        send(chat_id, "🐟 ماهی نداری! اول برو ماهیگیری.")
        return

    # هر ماهی یک واحد سیری می‌دهد؛ ماهی ۵ شکم را کامل پر می‌کند.
    with db() as c:
        c.execute("""
        UPDATE users
        SET fish=fish-1,
            hunger=MIN(5, hunger+1)
        WHERE user_id=?
        """, (user_id,))

    send(chat_id, "😻 نوش جان گربه‌ات! شکمش سیرتر شد.")


# =====================================
# PASSIVE INCOME AND UPGRADES
# =====================================

def income_rate(cat_level):
    return cat_level * 2


def claim_income(user_id, chat_id, name):
    u = get_user(user_id, name)
    now = time.time()

    last = u["last_income"] or now
    hours = (now - last) / 3600

    if hours < 1:
        send(chat_id, "⏳ درآمد بعدی هنوز آماده نشده؛ حداقل یک ساعت صبر کن.")
        return

    earned = round(hours * income_rate(u["cat_level"]), 2)

    with db() as c:
        c.execute("""
        UPDATE users
        SET points=points+?,
            last_income=?
        WHERE user_id=?
        """, (earned, now, user_id))

    send(
        chat_id,
        f"💰 درآمد گربه جمع‌آوری شد!\n\n"
        f"🐈 درآمد: +{earned:g} میوپوینت\n"
        f"⭐ درآمد ساعتی فعلی: {income_rate(u['cat_level'])} میوپوینت"
    )


def upgrade_cat(user_id, chat_id, name):
    u = get_user(user_id, name)

    cost = u["cat_level"] * 100

    if u["cat_level"] >= len(RANKS):
        send(chat_id, "👑 گربه‌ات به بالاترین درجه رسیده!")
        return

    if u["points"] < cost:
        send(
            chat_id,
            f"❌ موجودی کافی نیست.\n"
            f"💰 هزینه ارتقا: {cost} میوپوینت"
        )
        return

    with db() as c:
        c.execute("""
        UPDATE users
        SET points=points-?,
            cat_level=cat_level+1
        WHERE user_id=?
        """, (cost, user_id))

    new_level = u["cat_level"] + 1

    send(
        chat_id,
        f"🎉 گربه‌ات ارتقا پیدا کرد!\n\n"
        f"🏅 درجه جدید: {RANKS[new_level - 1]}\n"
        f"⭐ سطح: {new_level}\n"
        f"💰 درآمد ساعتی: {income_rate(new_level)} میوپوینت"
    )


# =====================================
# GAME BET SETUP
# =====================================

def ask_bet(user_id, chat_id, game):
    result = send(
        chat_id,
        f"🎮 بازی {GAME_NAMES[game]}\n\n"
        "💰 مبلغ شرط رو به صورت عدد بفرست.\n"
        "حتماً روی همین پیام ریپلای کن.\n\n"
        "برای لغو، بنویس: لغو"
    )

    if not result:
        return

    prompt = result.get("result", {})

    with db() as c:
        c.execute("""
        INSERT OR REPLACE INTO pending(user_id, chat_id, prompt_id, game)
        VALUES(?, ?, ?, ?)
        """, (
            user_id,
            chat_id,
            prompt.get("message_id"),
            game
        ))


def create_room(user_id, name, chat_id, game, stake):
    u = get_user(user_id, name)

    if stake <= 0 or u["points"] < stake:
        send(chat_id, "❌ موجودی کافی نیست یا مبلغ شرط نامعتبره.")
        return

    with db() as c:
        c.execute(
            "UPDATE users SET points=points-? WHERE user_id=?",
            (stake, user_id)
        )

        cur = c.execute("""
        INSERT INTO rooms(chat_id, creator, game, stake)
        VALUES(?, ?, ?, ?)
        """, (chat_id, user_id, game, stake))

        room_id = cur.lastrowid

        c.execute("""
        INSERT INTO players(room_id, user_id, name, stake)
        VALUES(?, ?, ?, ?)
        """, (room_id, user_id, name, stake))

    send(
        chat_id,
        f"🎮 اتاق بازی {GAME_NAMES[game]} ساخته شد!\n\n"
        f"🆔 شماره بازی: {room_id}\n"
        f"👤 سازنده: {name}\n"
        f"💰 شرط هر نفر: {stake:g} میوپوینت\n"
        f"👥 بقیه اعضا هم می‌تونن شرکت کنن.\n\n"
        "سازنده بعد از ورود بازیکنان می‌تونه بازی رو شروع کنه.",
        {
            "inline_keyboard": [
                [
                    {"text": "➕ شرکت در بازی", "callback_data": f"join:{room_id}"}
                ],
                [
                    {"text": "🚀 شروع بازی", "callback_data": f"start:{room_id}"}
                ]
            ]
        }
    )


def join_room(room_id, user_id, name, chat_id):
    with db() as c:
        room = c.execute(
            "SELECT * FROM rooms WHERE id=? AND status='open'",
            (room_id,)
        ).fetchone()

        if not room:
            send(chat_id, "❌ این اتاق وجود نداره یا بسته شده.")
            return

        exists = c.execute("""
        SELECT 1 FROM players WHERE room_id=? AND user_id=?
        """, (room_id, user_id)).fetchone()

        if exists:
            send(chat_id, "تو قبلاً وارد این بازی شدی!")
            return

        u = c.execute(
            "SELECT points FROM users WHERE user_id=?",
            (user_id,)
        ).fetchone()

        if not u or u["points"] < room["stake"]:
            send(chat_id, "❌ میوپوینت کافی برای شرکت نداری.")
            return

        c.execute(
            "UPDATE users SET points=points-? WHERE user_id=?",
            (room["stake"], user_id)
        )

        c.execute("""
        INSERT INTO players(room_id, user_id, name, stake)
        VALUES(?, ?, ?, ?)
        """, (room_id, user_id, name, room["stake"]))

    send(chat_id, f"✅ {name} وارد بازی شماره {room_id} شد!")


# =====================================
# GAME RESULTS
# =====================================

def play_result(game):
    if game == "dart":
        n = random.randint(1, 100)
        if n <= 20:
            return 2.5, "🎯 وسط هدف!"
        elif n <= 60:
            return 1.5, "🎯 کنار هدف!"
        return 0, "❌ بیرون هدف!"

    if game == "football":
        if random.random() < 0.5:
            return 2, "⚽ گلللل!"
        return 0, "🥅 توپ وارد دروازه نشد!"

    if game == "bowling":
        n = random.randint(1, 100)
        if n <= 15:
            return 4, "🎳 همه پین‌ها افتادن!"
        elif n <= 55:
            return 2, "🎳 نصف پین‌ها افتادن!"
        return 0, "🎳 هیچ پینی نیفتاد!"

    if game == "casino":
        symbols = ["🍋", "🍒", "🍇", "⭐", "🔔"]
        result = [random.choice(symbols) for _ in range(3)]

        if result[0] == result[1] == result[2]:
            return 3, "🎰 سه نماد یکسان!"
        elif result[0] == result[1] or result[0] == result[2] or result[1] == result[2]:
            return 1.5, "🎰 دو نماد یکسان!"
        elif result[2] == "🍋":
            return 1, "🍋 لیموی آخر! شرط برگشت."
        return 0, "🎰 این بار برنده نشدی!"

    return 0, "نتیجه نامشخص"


def finish_room(room_id, user_id, chat_id):
    with db() as c:
        room = c.execute(
            "SELECT * FROM rooms WHERE id=? AND status='open'",
            (room_id,)
        ).fetchone()

        if not room:
            send(chat_id, "این بازی قبلاً تمام شده یا وجود نداره.")
            return

        if room["creator"] != user_id:
            send(chat_id, "فقط سازنده اتاق می‌تونه بازی رو شروع کنه.")
            return

        players = c.execute(
            "SELECT * FROM players WHERE room_id=?",
            (room_id,)
        ).fetchall()

        if not players:
            return

        c.execute(
            "UPDATE rooms SET status='finished' WHERE id=?",
            (room_id,)
        )

    lines = [f"🏁 نتیجه بازی {GAME_NAMES[room['game']]} شماره {room_id}\n"]

    for player in players:
        multiplier, description = play_result(room["game"])
        stake = player["stake"]
        payout = round(stake * multiplier, 2)

        if payout:
            change_points(player["user_id"], payout)

        net = round(payout - stake, 2)

        if net > 0:
            status = f"🎉 سود: +{net:g}"
        elif net == 0:
            status = "➖ بدون سود و ضرر"
        else:
            status = f"❌ ضرر: {net:g}"

        lines.append(
            f"\n👤 {player['name']}\n"
            f"{description}\n"
            f"💰 شرط: {stake:g}\n"
            f"🏆 دریافتی: {payout:g}\n"
            f"{status} میوپوینت"
        )

    send(chat_id, "\n".join(lines))


# =====================================
# HANDLE REPLIED BET
# =====================================

def handle_bet(message, user_id, name, chat_id):
    reply = message.get("reply_to_message") or {}
    text = (message.get("text") or "").strip()

    with db() as c:
        p = c.execute(
            "SELECT * FROM pending WHERE user_id=?",
            (user_id,)
        ).fetchone()

    if not p:
        return False

    if p["chat_id"] != chat_id or p["prompt_id"] != reply.get("message_id"):
        return False

    if text == "لغو":
        with db() as c:
            c.execute("DELETE FROM pending WHERE user_id=?", (user_id,))
        send(chat_id, "بازی لغو شد.")
        return True

    try:
        stake = float(text.replace(",", "").replace("٬", ""))
    except ValueError:
        send(chat_id, "❌ فقط مبلغ عددی بفرست و روی پیام شرط ریپلای کن.")
        return True

    with db() as c:
        c.execute("DELETE FROM pending WHERE user_id=?", (user_id,))

    create_room(user_id, name, chat_id, p["game"], stake)
    return True


# =====================================
# MESSAGE HANDLER
# =====================================

def handle_message(message):
    chat = message.get("chat") or {}
    sender = message.get("from") or {}

    chat_id = chat.get("id")
    user_id = sender.get("id")
    name = sender.get("first_name") or sender.get("username") or "Player"
    text = (message.get("text") or "").strip()

    if not chat_id or not user_id:
        return

    get_user(user_id, name)

    if handle_bet(message, user_id, name, chat_id):
        return

    command = text.split()[0].lower() if text else ""

    if command in ["/start", "/start@meowbot"]:
        welcome(chat_id)
        return

    if command in ["/help", "راهنما"]:
        send(
            chat_id,
            "🐈 راهنمای Meow\n\n"
            "🐾 میو / مع / meow: دریافت میوپوینت\n"
            "/wallet : کیف پول\n"
            "/cat : وضعیت گربه\n"
            "/fish : ماهیگیری\n"
            "/income : دریافت درآمد\n"
            "/upgrade : ارتقای گربه\n"
            "/meow : منوی بازی‌ها (در گپ با ریپلای)",
            main_menu()
        )
        return

    if command == "/wallet":
        wallet(user_id, chat_id, name)
        return

    if command == "/cat":
        cat_info(user_id, chat_id, name)
        return

    if command == "/fish":
        fishing(user_id, chat_id, name)
        return

    if command == "/income":
        claim_income(user_id, chat_id, name)
        return

    if command == "/upgrade":
        upgrade_cat(user_id, chat_id, name)
        return

    if command == "/meow":
        if chat.get("type") in ["group", "supergroup"]:
            if not message.get("reply_to_message"):
                send(chat_id, "برای باز کردن بازی‌ها، اول روی یک پیام ریپلای کن و /meow رو بفرست.")
                return

        send(chat_id, "🐈 منوی Meow\nیکی از گزینه‌ها رو انتخاب کن:", main_menu())
        return

    if text.lower() in ["میو", "مع", "meow"]:
        give_meow(user_id, name, chat_id)


# =====================================
# CALLBACK HANDLER
# =====================================

def handle_callback(callback):
    callback_id = callback.get("id")
    data = callback.get("data") or ""
    sender = callback.get("from") or {}
    user_id = sender.get("id")
    name = sender.get("first_name") or sender.get("username") or "Player"

    msg = callback.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")

    if not user_id or not chat_id:
        answer(callback_id, "خطا در شناسایی کاربر")
        return

    get_user(user_id, name)

    if data == "games":
        answer(callback_id)
        send(chat_id, "🎮 کدوم بازی رو انتخاب می‌کنی؟", game_menu())
        return

    if data.startswith("game:"):
        game = data.split(":", 1)[1]

        if game not in GAME_NAMES:
            answer(callback_id, "بازی نامعتبره")
            return

        answer(callback_id, "مبلغ شرط رو بفرست")
        ask_bet(user_id, chat_id, game)
        return

    if data == "wallet":
        answer(callback_id)
        wallet(user_id, chat_id, name)
        return

    if data == "cat":
        answer(callback_id)
        cat_info(user_id, chat_id, name)
        return

    if data == "fish":
        answer(callback_id)
        fishing(user_id, chat_id, name)
        return

    if data == "feed":
        answer(callback_id)
        feed_cat(user_id, chat_id, name)
        return

    if data == "income":
        answer(callback_id)
        claim_income(user_id, chat_id, name)
        return

    if data == "upgrade":
        answer(callback_id)
        upgrade_cat(user_id, chat_id, name)
        return

    if data.startswith("join:"):
        try:
            room_id = int(data.split(":")[1])
        except ValueError:
            answer(callback_id, "شناسه بازی نامعتبره")
            return

        answer(callback_id, "در حال ثبت‌نام...")
        join_room(room_id, user_id, name, chat_id)
        return

    if data.startswith("start:"):
        try:
            room_id = int(data.split(":")[1])
        except ValueError:
            answer(callback_id, "شناسه بازی نامعتبره")
            return

        answer(callback_id, "بازی در حال اجراست!")
        finish_room(room_id, user_id, chat_id)
        return

    answer(callback_id, "دستور نامعتبره")


# =====================================
# WEBHOOK
# =====================================

@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "status": "online",
        "bot": "Meow",
        "platform": "Catroom",
        "version": "1.0"
    })


@app.route("/webhook", methods=["POST"])
def webhook():
    if SECRET:
        received = request.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )

        if received != SECRET:
            return jsonify({"ok": False}), 403

    data = request.get_json(silent=True) or {}

    try:
        if isinstance(data.get("message"), dict):
            handle_message(data["message"])

        if isinstance(data.get("callback_query"), dict):
            handle_callback(data["callback_query"])

    except Exception:
        log.exception("Webhook processing error")

    return jsonify({"ok": True}), 200


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
