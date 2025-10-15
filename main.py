# bot.py
import os
import time
import sqlite3
import threading
from telebot import TeleBot, types, apihelper

# ========== Настройки ==========
BOT_TOKEN = "8237152674:AAFlrtaF8tVPBuPlAZvAKSrhDKGFmd1LHNk"  # <- Вставь свой токен
START_BONUS = 10      # бонус при первой регистрации
REF_BONUS = 10        # бонус за реферала
DB_FILE = "topcoin_v2.db"

bot = TeleBot(BOT_TOKEN)

# ========== БД: создание / миграции ==========
conn = sqlite3.connect(DB_FILE, check_same_thread=False)
cursor = conn.cursor()

# users: реестр пользователей
cursor.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    balance INTEGER DEFAULT 0,
    referred_by INTEGER DEFAULT 0,
    created_at INTEGER DEFAULT (strftime('%s','now'))
)
""")

# tasks: задания, которые создают пользователи
cursor.execute("""
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER,
    title TEXT,
    description TEXT,
    link TEXT,
    reward INTEGER DEFAULT 0,
    requires_screenshot INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1,
    created_at INTEGER DEFAULT (strftime('%s','now'))
)
""")

# performances: попытки выполнения (pending -> approved/rejected)
cursor.execute("""
CREATE TABLE IF NOT EXISTS performances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    performer_id INTEGER,
    status TEXT DEFAULT 'pending', -- pending/approved/rejected/auto
    screenshot_file_id TEXT,
    note TEXT,
    created_at INTEGER DEFAULT (strftime('%s','now')),
    updated_at INTEGER
)
""")

# rooms: чат между исполнителем и автором (опционально)
cursor.execute("""
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    owner_id INTEGER,
    performer_id INTEGER,
    status TEXT DEFAULT 'open', -- open/closed/canceled
    created_at INTEGER DEFAULT (strftime('%s','now')),
    closed_at INTEGER
)
""")

conn.commit()

# ========== Вспомогательные функции ==========
def ensure_user(user, referrer=0):
    """Добавляет пользователя при первом обращении; возвращает True если новый"""
    cursor.execute("SELECT user_id FROM users WHERE user_id=?", (user.id,))
    if cursor.fetchone() is None:
        cursor.execute(
            "INSERT INTO users (user_id, username, first_name, balance, referred_by) VALUES (?, ?, ?, ?, ?)",
            (user.id, user.username or '', user.first_name or '', START_BONUS, referrer or 0)
        )
        conn.commit()
        # если есть рефер — добавляем бонус реферу
        if referrer and referrer != user.id:
            try:
                cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (REF_BONUS, referrer))
                conn.commit()
            except Exception:
                pass
        return True
    else:
        # обновим username/first_name на всякий случай
        cursor.execute("UPDATE users SET username=?, first_name=? WHERE user_id=?", (user.username or '', user.first_name or '', user.id))
        conn.commit()
        return False

def get_balance(user_id):
    cursor.execute("SELECT balance FROM users WHERE user_id=?", (user_id,))
    r = cursor.fetchone()
    return r[0] if r else 0

def add_balance(user_id, amount):
    cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (amount, user_id))
    conn.commit()

def format_time(ts):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(int(ts)))

def user_display(uid):
    cursor.execute("SELECT username, first_name FROM users WHERE user_id=?", (uid,))
    r = cursor.fetchone()
    if not r:
        return f"User {uid}"
    username, first_name = r
    if username:
        return f"@{username}"
    return first_name or f"User {uid}"

# ========== /start ==========
@bot.message_handler(commands=['start'])
def cmd_start(m):
    args = m.text.split()
    ref = 0
    if len(args) > 1:
        try:
            ref = int(args[1])
        except:
            ref = 0
    was_new = ensure_user(m.from_user, referrer=ref)
    text = (
        "👋 Добро пожаловать в *TopCoin Bot*!\n\n"
        "💡 Это бот для взаимного продвижения: вы приглашаете людей — получаете TopCoin, "
        "создаёте задания (подписки, лайки и т.д.) и выполняете задания других.\n\n"
        "🔁 Важное: всё построено на честной взаимности — помогая другим, вы продвигаете себя.\n\n"
        "🔹 Меню внизу: Создать задание / Выполнить задания / Баланс / Мои задания / Рефералы\n"
        "🔐 При создании задания награда резервируется (эскроу)."
    )
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("➕ Создать задание", "🎯 Выполнить задания")
    kb.add("📋 Мои задания", "💰 Баланс")
    kb.add("👥 Рефералы")
    bot.send_message(m.chat.id, text, parse_mode="Markdown", reply_markup=kb)

# ========== Создание задания ==========
create_states = {}  # user_id -> state dict

@bot.message_handler(func=lambda m: m.text == "➕ Создать задание")
def start_create(m):
    ensure_user(m.from_user)
    create_states[m.from_user.id] = {"step": "title"}
    bot.send_message(m.chat.id, "📝 Введи *название* задания:", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.from_user.id in create_states and create_states[m.from_user.id]['step']=='title')
def create_title(m):
    create_states[m.from_user.id]['title'] = m.text.strip()
    create_states[m.from_user.id]['step'] = 'description'
    bot.send_message(m.chat.id, "✍️ Введи *описание* задания (что должен сделать исполнитель):", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.from_user.id in create_states and create_states[m.from_user.id]['step']=='description')
def create_description(m):
    create_states[m.from_user.id]['description'] = m.text.strip()
    create_states[m.from_user.id]['step'] = 'link'
    bot.send_message(m.chat.id, "🔗 Вставь *ссылку* (куда перейти для выполнения):", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.from_user.id in create_states and create_states[m.from_user.id]['step']=='link')
def create_link(m):
    link = m.text.strip()
    if not (link.startswith("http://") or link.startswith("https://") or link.startswith("t.me/")):
        bot.send_message(m.chat.id, "⚠️ Ссылка должна начинаться с http/https или t.me/. Попробуй ещё раз.")
        return
    create_states[m.from_user.id]['link'] = link
    create_states[m.from_user.id]['step'] = 'reward'
    bot.send_message(m.chat.id, "💰 Укажи *награду* (число TopCoin):", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.from_user.id in create_states and create_states[m.from_user.id]['step']=='reward')
def create_reward(m):
    try:
        reward = int(m.text.strip())
        if reward <= 0:
            raise ValueError()
    except:
        bot.send_message(m.chat.id, "⚠️ Введи положительное целое число.")
        return
    owner = m.from_user.id
    balance = get_balance(owner)
    if balance < reward:
        bot.send_message(m.chat.id, f"❌ У тебя недостаточно TopCoin. Баланс: {balance}")
        create_states.pop(owner, None)
        return
    create_states[owner]['reward'] = reward
    create_states[owner]['step'] = 'screenshot'
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("Да, требуется скрин", callback_data="reqscr_yes"),
           types.InlineKeyboardButton("Нет, не требуется", callback_data="reqscr_no"))
    bot.send_message(m.chat.id, "📸 Нужно ли требовать подтверждение — *скриншот* от исполнителя?", parse_mode="Markdown", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data in ("reqscr_yes","reqscr_no"))
def cb_reqscr(c):
    uid = c.from_user.id
    if uid not in create_states:
        bot.answer_callback_query(c.id, "Состояние создания не найдено.")
        return
    requires = 1 if c.data == "reqscr_yes" else 0
    st = create_states[uid]
    # списываем эскроу
    add_balance(uid, -st['reward'])
    cursor.execute("""
        INSERT INTO tasks (owner_id, title, description, link, reward, requires_screenshot)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (uid, st['title'], st['description'], st['link'], st['reward'], requires))
    conn.commit()
    task_id = cursor.lastrowid
    bot.answer_callback_query(c.id, "✅ Задание создано и оплата зарезервирована.")
    bot.send_message(uid, f"✅ Задание #{task_id} создано: *{st['title']}*\nНаграда: {st['reward']} TopCoin\nТребуется скрин: {'Да' if requires else 'Нет'}", parse_mode="Markdown")
    create_states.pop(uid, None)

# ========== Просмотр / выполнение заданий ==========
@bot.message_handler(func=lambda m: m.text == "🎯 Выполнить задания")
def list_tasks(m):
    ensure_user(m.from_user)
    user_id = m.from_user.id
    cursor.execute("SELECT id, owner_id, title, description, link, reward, requires_screenshot FROM tasks WHERE active=1 ORDER BY id DESC")
    rows = cursor.fetchall()
    found = False
    for r in rows:
        tid, owner_id, title, description, link, reward, requires = r
        if owner_id == user_id:
            continue  # не показываем свои задания
        found = True
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(types.InlineKeyboardButton("🌐 Перейти", url=link))
        kb.add(types.InlineKeyboardButton("💬 Открыть чат", callback_data=f"openroom_{tid}"))
        kb.add(types.InlineKeyboardButton("✅ Выполнить", callback_data=f"perform_{tid}"))
        kb.add(types.InlineKeyboardButton("ℹ️ Описание", callback_data=f"info_{tid}"))
        bot.send_message(m.chat.id, f"🧾 #{tid} • *{title}*\n{description}\n💰 {reward} TopCoin\nТребуется скрин: {'Да' if requires else 'Нет'}", reply_markup=kb, parse_mode="Markdown")
    if not found:
        bot.send_message(m.chat.id, "🔎 Пока нет доступных заданий (или все ваши).")

# Инфо о задании
@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("info_"))
def cb_info(c):
    tid = int(c.data.split("_",1)[1])
    cursor.execute("SELECT owner_id, title, description, link, reward, requires_screenshot, created_at FROM tasks WHERE id=?", (tid,))
    r = cursor.fetchone()
    if not r:
        bot.answer_callback_query(c.id, "Задание не найдено.")
        return
    owner_id, title, desc, link, reward, requires, created_at = r
    bot.answer_callback_query(c.id, "Инфо отправлено в чат.")
    bot.send_message(c.from_user.id, f"🔎 #{tid} • *{title}*\n{desc}\n🔗 {link}\n💰 {reward} TopCoin\nТребуется скрин: {'Да' if requires else 'Нет'}\nСоздано: {format_time(created_at)}", parse_mode="Markdown")

# ========== Создание комнаты (чат) ==========
def open_room(task_id, owner_id, performer_id):
    # если уже есть открытая комната для этой пары и этого задания — не создаём новую
    cursor.execute("SELECT id FROM rooms WHERE task_id=? AND owner_id=? AND performer_id=? AND status='open'", (task_id, owner_id, performer_id))
    if cursor.fetchone():
        return
    cursor.execute("INSERT INTO rooms (task_id, owner_id, performer_id) VALUES (?, ?, ?)", (task_id, owner_id, performer_id))
    conn.commit()
    rid = cursor.lastrowid
    # уведомляем участников
    try:
        kb_perf = types.InlineKeyboardMarkup()
        kb_perf.add(types.InlineKeyboardButton("🔗 Перейти по ссылке задания", url=cursor.execute("SELECT link FROM tasks WHERE id=?", (task_id,)).fetchone()[0]))
        kb_perf.add(types.InlineKeyboardButton("🚪 Закрыть чат", callback_data=f"close_room_{rid}"))
        bot.send_message(performer_id, f"💬 Открыта комната #{rid} для задания #{task_id}. Можете общаться через бота — я пересылаю сообщения.", reply_markup=kb_perf)
    except:
        pass
    try:
        kb_owner = types.InlineKeyboardMarkup()
        kb_owner.add(types.InlineKeyboardButton("🚪 Закрыть чат", callback_data=f"close_room_{rid}"))
        bot.send_message(owner_id, f"💬 Открыта комната #{rid} — исполнитель присоединился. Можете общаться через бота.", reply_markup=kb_owner)
    except:
        pass

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("openroom_"))
def cb_openroom(c):
    tid = int(c.data.split("_",1)[1])
    # получим задачу
    cursor.execute("SELECT owner_id FROM tasks WHERE id=?", (tid,))
    r = cursor.fetchone()
    if not r:
        bot.answer_callback_query(c.id, "Задание не найдено.")
        return
    owner_id = r[0]
    performer_id = c.from_user.id
    if owner_id == performer_id:
        bot.answer_callback_query(c.id, "❌ Нельзя открыть чат с самим собой.")
        return
    open_room(tid, owner_id, performer_id)
    bot.answer_callback_query(c.id, "Чат создан — проверь личные сообщения.")

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("close_room_"))
def cb_close_room(c):
    rid = int(c.data.split("_",2)[1])
    cursor.execute("SELECT owner_id, performer_id, status FROM rooms WHERE id=?", (rid,))
    r = cursor.fetchone()
    if not r:
        bot.answer_callback_query(c.id, "Комната не найдена.")
        return
    owner_id, performer_id, status = r
    if c.from_user.id not in (owner_id, performer_id):
        bot.answer_callback_query(c.id, "Только участники могут закрывать комнату.")
        return
    cursor.execute("UPDATE rooms SET status='closed', closed_at=strftime('%s','now') WHERE id=?", (rid,))
    conn.commit()
    bot.answer_callback_query(c.id, "Комната закрыта.")
    try:
        bot.send_message(owner_id, f"Комната #{rid} закрыта.")
        bot.send_message(performer_id, f"Комната #{rid} закрыта.")
    except:
        pass

# ========== Обработка нажатия "Выполнить" ==========
@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("perform_"))
def cb_perform(c):
    tid = int(c.data.split("_",1)[1])
    performer_id = c.from_user.id
    cursor.execute("SELECT owner_id, title, reward, requires_screenshot, active FROM tasks WHERE id=?", (tid,))
    row = cursor.fetchone()
    if not row:
        bot.answer_callback_query(c.id, "Задание не найдено.")
        return
    owner_id, title, reward, requires, active = row
    if owner_id == performer_id:
        bot.answer_callback_query(c.id, "❌ Нельзя выполнять своё задание.")
        return
    if not active:
        bot.answer_callback_query(c.id, "❌ Задание не активно.")
        return

    # создаём запись выполнения
    cursor.execute("INSERT INTO performances (task_id, performer_id, status) VALUES (?, ?, 'pending')", (tid, performer_id))
    conn.commit()
    perf_id = cursor.lastrowid

    # если подтверждение не требуется — автоматически начисляем
    if requires == 0:
        add_balance(performer_id, reward)
        cursor.execute("UPDATE performances SET status='auto', updated_at=strftime('%s','now') WHERE id=?", (perf_id,))
        conn.commit()
        bot.answer_callback_query(c.id, f"✅ Выполнение засчитано автоматически! Тебе начислено {reward} TopCoin.")
        # уведомим автора
        try:
            bot.send_message(owner_id, f"👤 Пользователь {user_display(performer_id)} выполнил задание #{tid} — автоматическое подтверждение.")
        except:
            pass
        return

    # если требуется скрин — просим отправить фото
    bot.answer_callback_query(c.id, "📸 Отправь скриншот выполнения в этот чат. Я перешлю его автору для проверки.")
    # пометим: performer должен отправить фото, мы сопоставим по последней записи performances
    # сохраняем perf_id в памяти временно (можно искать по (task_id, performer_id, pending))
    try:
        bot.send_message(performer_id, f"📸 Пожалуйста, пришли скрин задания *{title}* (задание #{tid}).", parse_mode="Markdown")
    except:
        pass

# ========== Обработка фото как скриншота для pending performance ==========
@bot.message_handler(content_types=['photo', 'document'])
def handle_media(message):
    # работаем только в личке
    if message.chat.type != 'private':
        return
    ensure_user(message.from_user)
    user_id = message.from_user.id
    # находим последний pending performance от этого пользователя
    cursor.execute("SELECT id, task_id, created_at FROM performances WHERE performer_id=? AND status='pending' ORDER BY created_at DESC LIMIT 1", (user_id,))
    p = cursor.fetchone()
    if not p:
        # возможно пользователь отправляет медиа как обычное сообщение
        return
    perf_id, task_id, created_at = p
    # получим file_id
    file_id = None
    if message.content_type == 'photo':
        file_id = message.photo[-1].file_id
    elif message.content_type == 'document':
        file_id = message.document.file_id
    else:
        return
    # обновляем запись выполнения
    cursor.execute("UPDATE performances SET screenshot_file_id=?, updated_at=strftime('%s','now') WHERE id=?", (file_id, perf_id))
    conn.commit()
    # отправляем скрин автору с кнопками Подтвердить/Отклонить
    cursor.execute("SELECT owner_id, title, reward FROM tasks WHERE id=?", (task_id,))
    t = cursor.fetchone()
    if not t:
        bot.send_message(user_id, "Ошибка: задание не найдено.")
        return
    owner_id, title, reward = t
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton("✅ Подтвердить", callback_data=f"approve_{perf_id}"),
           types.InlineKeyboardButton("❌ Отклонить", callback_data=f"reject_{perf_id}"))
    caption = f"📸 Скрин от {user_display(user_id)} для задания *{title}* (#{task_id}).\nНаграда: {reward} TopCoin"
    try:
        bot.send_photo(owner_id, file_id, caption=caption, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        # если не удалось отправить фото артому (например заблокировал бота)
        bot.send_message(user_id, "⚠️ Не удалось отправить скрин автору — возможно, он недоступен.")
        return
    bot.send_message(user_id, "✅ Скрин отправлен автору. Ожидаем подтверждения.")

# ========== Обработка approve/reject ==========
@bot.callback_query_handler(func=lambda c: c.data and (c.data.startswith("approve_") or c.data.startswith("reject_")))
def cb_approve_reject(c):
    parts = c.data.split("_",1)
    action = parts[0]
    perf_id = int(parts[1])
    cursor.execute("SELECT task_id, performer_id, status FROM performances WHERE id=?", (perf_id,))
    r = cursor.fetchone()
    if not r:
        bot.answer_callback_query(c.id, "Запись не найдена.")
        return
    task_id, performer_id, status = r
    if status != 'pending':
        bot.answer_callback_query(c.id, "Эта заявка уже обработана.")
        return
    # проверка прав: только владелец задания может подтверждать
    cursor.execute("SELECT owner_id, reward FROM tasks WHERE id=?", (task_id,))
    t = cursor.fetchone()
    if not t:
        bot.answer_callback_query(c.id, "Задание не найдено.")
        return
    owner_id, reward = t
    if c.from_user.id != owner_id:
        bot.answer_callback_query(c.id, "Только автор задания может подтверждать/отклонять скрин.")
        return

    if action == "approve":
        # начисляем награду исполнителю
        add_balance(performer_id, reward)
        cursor.execute("UPDATE performances SET status='approved', updated_at=strftime('%s','now') WHERE id=?", (perf_id,))
        conn.commit()
        bot.answer_callback_query(c.id, "✅ Вы подтвердили выполнение — награда начислена исполнителю.")
        try:
            bot.send_message(performer_id, f"🎉 Ваш скрин подтвержден автором. Вам начислено {reward} TopCoin.")
        except:
            pass
    else:
        cursor.execute("UPDATE performances SET status='rejected', updated_at=strftime('%s','now') WHERE id=?", (perf_id,))
        conn.commit()
        bot.answer_callback_query(c.id, "❌ Вы отклонили выполнение.")
        try:
            bot.send_message(performer_id, "⚠️ Ваш скрин отклонён автором. Попробуйте ещё раз или свяжитесь с автором.")
        except:
            pass

# ========== Мои задания / Баланс / Рефералы ==========
@bot.message_handler(func=lambda m: m.text == "📋 Мои задания")
def my_tasks(m):
    ensure_user(m.from_user)
    uid = m.from_user.id
    cursor.execute("SELECT id, title, reward, requires_screenshot, active, created_at FROM tasks WHERE owner_id=? ORDER BY id DESC", (uid,))
    rows = cursor.fetchall()
    if not rows:
        bot.send_message(m.chat.id, "У тебя пока нет заданий.")
        return
    text = "📋 Твои задания:\n\n"
    for r in rows:
        tid, title, reward, req, active, created_at = r
        text += f"#{tid} • {title}\nНаграда: {reward} • Скрин: {'Да' if req else 'Нет'} • Статус: {'Активно' if active else 'Не активно'}\nСоздано: {format_time(created_at)}\n\n"
    bot.send_message(m.chat.id, text)

@bot.message_handler(func=lambda m: m.text == "💰 Баланс")
def cmd_balance(m):
    ensure_user(m.from_user)
    bal = get_balance(m.from_user.id)
    bot.send_message(m.chat.id, f"💰 Твой баланс: {bal} TopCoin")

@bot.message_handler(func=lambda m: m.text == "👥 Рефералы")
def cmd_refs(m):
    ensure_user(m.from_user)
    uid = m.from_user.id
    cursor.execute("SELECT COUNT(*) FROM users WHERE referred_by=?", (uid,))
    cnt = cursor.fetchone()[0]
    me = bot.get_me().username or "bot"
    ref_link = f"https://t.me/{me}?start={uid}"
    bot.send_message(m.chat.id, f"👥 Твои рефералы: {cnt}\n🔗 Ваша реф-ссылка:\n{ref_link}")

# ========== Пересылка сообщений между участниками комнаты ==========
def get_open_room_for_user(user_id):
    cursor.execute("SELECT id, task_id, owner_id, performer_id FROM rooms WHERE status='open' AND (owner_id=? OR performer_id=?)", (user_id, user_id))
    return cursor.fetchone()

@bot.message_handler(func=lambda m: True, content_types=['text','photo','document','video','voice','sticker'])
def relay_room_messages(m):
    # пересылаем только личные сообщения участникам открытой комнаты
    if m.chat.type != 'private':
        return
    r = get_open_room_for_user(m.from_user.id)
    if not r:
        return
    rid, task_id, owner_id, performer_id = r
    # определить собеседника
    other = performer_id if m.from_user.id == owner_id else owner_id
    prefix = f"[Комната #{rid}] {m.from_user.first_name or m.from_user.username}:"
    try:
        if m.content_type == 'text':
            bot.send_message(other, f"{prefix}\n{m.text}")
        elif m.content_type == 'photo':
            fid = m.photo[-1].file_id
            bot.send_message(other, prefix)
            bot.send_photo(other, fid, caption=m.caption or "")
        elif m.content_type == 'document':
            bot.send_message(other, prefix)
            bot.send_document(other, m.document.file_id)
        elif m.content_type == 'video':
            bot.send_message(other, prefix)
            bot.send_video(other, m.video.file_id)
        elif m.content_type == 'voice':
            bot.send_message(other, prefix)
            bot.send_voice(other, m.voice.file_id)
        elif m.content_type == 'sticker':
            bot.send_message(other, prefix)
            bot.send_sticker(other, m.sticker.file_id)
    except Exception as e:
        bot.send_message(m.chat.id, "⚠️ Не удалось переслать сообщение — собеседник мог заблокировать бота.")

# ========== Очистка старых pending / комнаты (фон) ==========
def cleanup_loop():
    while True:
        # закрыть комнаты старше 72 часов
        cursor.execute("SELECT id, created_at FROM rooms WHERE status='open'")
        rows = cursor.fetchall()
        now = int(time.time())
        for r in rows:
            rid, created_at = r
            if now - int(created_at or now) > 72*3600:
                cursor.execute("UPDATE rooms SET status='closed', closed_at=? WHERE id=?", (now, rid))
                conn.commit()
        # отклонить pending performance старше 48 часов
        cursor.execute("SELECT id, created_at, performer_id FROM performances WHERE status='pending'")
        rows = cursor.fetchall()
        for r in rows:
            pid, created_at, perf = r
            if now - int(created_at or now) > 48*3600:
                cursor.execute("UPDATE performances SET status='rejected', updated_at=? WHERE id=?", (now, pid))
                conn.commit()
        time.sleep(3600)

threading.Thread(target=cleanup_loop, daemon=True).start()

# ========== Запуск ==========
print("✅ Bot is running (TopCoin). Убедись, что вставил BOT_TOKEN в код.")
bot.infinity_polling()