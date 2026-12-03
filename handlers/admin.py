import asyncio
import html
import logging
from typing import Any
from aiogram import F, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_IDS, bot_config, payment_config
from data.database import Database
from handlers.user import (
    extract_question_payload,
    fmt_price,
    format_user_label,
    log_event,
    process_referral_payouts,
    question_kb,
)

router = Router()
logger = logging.getLogger(__name__)

DELETE_MODE_LABELS = {
    "off": "Выкл ❌",
    "all": "Для всех 👥",
    "premium": "Только Premium ⭐",
    "admin": "Только админы 🛡",
}
DELETE_MODE_CYCLE = ["off", "all", "premium", "admin"]

LOG_EVENT_LABELS = {
    "new_user": "👤 Новый пользователь",
    "new_message": "💌 Новое сообщение",
    "new_reply": "💬 Новый ответ",
    "payment_manual": "💳 Новый платёж по карте",
    "payment_cryptobot": "💎 Новый платёж CryptoBot",
}


class AdminState(StatesGroup):
    broadcast = State()
    askall = State()
    premium_uid = State()
    premium_days = State()
    revoke_uid = State()
    edit_card = State()
    edit_bank = State()
    edit_name = State()
    edit_comment = State()
    edit_crypto_token = State()
    add_pos_days = State()
    add_pos_price = State()
    edit_ref_percent = State()
    edit_log_chat = State()
    balance_user = State()
    balance_amount = State()


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def admin_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📊 Пользователи", callback_data="adm:stats"),
            InlineKeyboardButton(text="💰 Платежи", callback_data="adm:pay_stats"),
        ],
        [InlineKeyboardButton(text="📣 Рассылка", callback_data="adm:broadcast")],
        [InlineKeyboardButton(text="💌 Анонимный вопрос всем", callback_data="adm:askall")],
        [
            InlineKeyboardButton(text="⭐ Выдать Premium", callback_data="adm:premium"),
            InlineKeyboardButton(text="🚫 Снять Premium", callback_data="adm:revoke"),
        ],
        [InlineKeyboardButton(text="💵 Баланс пользователя", callback_data="adm:balance")],
        [InlineKeyboardButton(text="💳 Оплата и позиции", callback_data="adm:payment")],
        [InlineKeyboardButton(text="👥 Реферальная система", callback_data="adm:referral")],
        [InlineKeyboardButton(text="📜 Логирование", callback_data="adm:logging")],
        [InlineKeyboardButton(text="⚙️ Настройки функций", callback_data="adm:settings")],
    ])


def admin_back_kb(refresh_cb: str | None = None):
    rows = []
    if refresh_cb:
        rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data=refresh_cb)])
    rows.append([InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Настройки функций (data/bot_config.json) ---

def settings_kb(settings: dict[str, Any]):
    visit_on = bool(settings.get("notify_link_visit", True))
    restore_on = bool(settings.get("restore_enabled", True))
    del_mode = settings.get("delete_mode", "premium")

    visit_label = "👀 Переход по ссылке: Вкл ✅" if visit_on else "👀 Переход по ссылке: Выкл ❌"
    del_label = f"🗑 Удаление: {DELETE_MODE_LABELS.get(del_mode, del_mode)}"
    restore_label = "♻️ Восстановление (Premium): Вкл ✅" if restore_on else "♻️ Восстановление (Premium): Выкл ❌"

    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=visit_label, callback_data="admset:visit")],
        [InlineKeyboardButton(text=del_label, callback_data="admset:delete_mode")],
        [InlineKeyboardButton(text=restore_label, callback_data="admset:restore")],
        [InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")],
    ])


def settings_text(settings: dict[str, Any]) -> str:
    visit_str = "Включено ✅" if settings.get("notify_link_visit", True) else "Выключено ❌"
    del_str = DELETE_MODE_LABELS.get(settings.get("delete_mode", "premium"), "Только Premium ⭐")
    restore_str = "Включено ✅" if settings.get("restore_enabled", True) else "Выключено ❌"
    return (
        "⚙️ <b>Настройки функций бота</b>\n\n"
        f"• Уведомление о переходе по ссылке: <b>{visit_str}</b>\n"
        f"• Удаление отправленных вопросов: <b>{del_str}</b>\n"
        f"• Восстановление удалённых вопросов получателем (Premium): <b>{restore_str}</b>\n\n"
        "<i>Все настройки сохраняются в data/bot_config.json</i>"
    )


# --- Логирование событий (data/bot_config.json) ---

def logging_menu_text(cfg: dict[str, Any]) -> str:
    log_cfg = cfg.get("logging", {})
    enabled = bool(log_cfg.get("enabled", False))
    chat_id = log_cfg.get("chat_id")
    events = log_cfg.get("events", {})

    dest = f"<code>{chat_id}</code>" if chat_id else "ЛС всех админов (по умолчанию)"
    ev_lines = []
    for key, label in LOG_EVENT_LABELS.items():
        state_str = "Вкл ✅" if events.get(key, True) else "Выкл ❌"
        ev_lines.append(f"• {label}: <b>{state_str}</b>")

    return (
        "📜 <b>Логирование событий</b>\n\n"
        f"Логирование: <b>{'Включено ✅' if enabled else 'Выключено ❌'}</b>\n"
        f"Куда отправлять: {dest}\n\n"
        "<b>События:</b>\n"
        + "\n".join(ev_lines)
        + "\n\n<i>Нажмите на событие, чтобы включить или выключить его:</i>"
    )


def logging_menu_kb(cfg: dict[str, Any]):
    log_cfg = cfg.get("logging", {})
    enabled = bool(log_cfg.get("enabled", False))
    chat_id = log_cfg.get("chat_id")
    events = log_cfg.get("events", {})

    rows = [
        [InlineKeyboardButton(
            text=f"📜 Логирование: {'Вкл ✅' if enabled else 'Выкл ❌'}",
            callback_data="admlog:toggle",
        )],
        [InlineKeyboardButton(text="💬 Указать чат/канал для логов", callback_data="admlog:set_chat")],
    ]
    if chat_id:
        rows.append([InlineKeyboardButton(text="🗑 Сбросить чат (в ЛС админам)", callback_data="admlog:clear_chat")])

    for key, label in LOG_EVENT_LABELS.items():
        on = bool(events.get(key, True))
        rows.append([InlineKeyboardButton(
            text=f"{label}: {'Вкл ✅' if on else 'Выкл ❌'}",
            callback_data=f"admlog:ev:{key}",
        )])

    rows.append([InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Настройки оплаты и позиций (data/payment.json) ---

def payment_menu_text() -> str:
    cfg = payment_config.all()
    manual = cfg.get("manual", {})
    crypto = cfg.get("cryptobot", {})
    positions = payment_config.get_positions()

    m_state = "Вкл ✅" if manual.get("enabled", False) else "Выкл ❌"
    c_state = "Вкл ✅" if crypto.get("enabled", False) else "Выкл ❌"
    has_token = "Задан ✅" if payment_config.get_cryptobot_token() else "Не задан ❌"
    net = "Testnet" if crypto.get("testnet", False) else "Mainnet"
    pos_lines = "\n".join(
        f"  • {p['days']} дн. — {fmt_price(p['price'])} ₽" for p in positions
    ) or "  <i>Нет позиций</i>"

    return (
        "💳 <b>Настройки оплаты и позиций</b>\n\n"
        f"<b>1. Ручная оплата (карта):</b> {m_state}\n"
        f"• Карта: <code>{html.escape(str(manual.get('card_number', '')))}</code>\n"
        f"• Банк: {html.escape(str(manual.get('bank_name', '')))}\n"
        f"• Получатель: {html.escape(str(manual.get('recipient_name', '')))}\n\n"
        f"<b>2. CryptoBot:</b> {c_state}\n"
        f"• Токен: {has_token} | Сеть: {net}\n\n"
        f"<b>Позиции Premium ({len(positions)}):</b>\n{pos_lines}\n\n"
        "<i>Настройки хранятся в data/payment.json</i>"
    )


def payment_menu_kb():
    cfg = payment_config.all()
    m_on = bool(cfg.get("manual", {}).get("enabled", False))
    c_on = bool(cfg.get("cryptobot", {}).get("enabled", False))
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"💳 Ручная оплата: {'Вкл ✅' if m_on else 'Выкл ❌'}",
            callback_data="admpay:toggle_manual",
        )],
        [InlineKeyboardButton(text="✏️ Реквизиты ручной оплаты", callback_data="admpay:manual_menu")],
        [InlineKeyboardButton(
            text=f"💎 CryptoBot: {'Вкл ✅' if c_on else 'Выкл ❌'}",
            callback_data="admpay:toggle_crypto",
        )],
        [InlineKeyboardButton(text="🔑 Настройки CryptoBot", callback_data="admpay:crypto_menu")],
        [InlineKeyboardButton(text="📦 Позиции (тарифы)", callback_data="admpay:positions")],
        [InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")],
    ])


def manual_edit_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Изменить номер карты", callback_data="admpay:edit_card")],
        [InlineKeyboardButton(text="🏦 Изменить банк", callback_data="admpay:edit_bank")],
        [InlineKeyboardButton(text="👤 Изменить имя получателя", callback_data="admpay:edit_name")],
        [InlineKeyboardButton(text="💬 Изменить комментарий", callback_data="admpay:edit_comment")],
        [InlineKeyboardButton(text="◀️ Назад к оплате", callback_data="adm:payment")],
    ])


def crypto_edit_kb():
    net = "Testnet" if payment_config.get("cryptobot", {}).get("testnet", False) else "Mainnet"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔑 Указать / сменить API токен", callback_data="admpay:edit_crypto_token")],
        [InlineKeyboardButton(text=f"🌐 Сеть: {net}", callback_data="admpay:toggle_testnet")],
        [InlineKeyboardButton(text="◀️ Назад к оплате", callback_data="adm:payment")],
    ])


def positions_kb():
    positions = payment_config.get_positions()
    rows = []
    for p in positions:
        rows.append([
            InlineKeyboardButton(
                text=f"🗑 Удалить: {p['days']} дн. — {fmt_price(p['price'])} ₽",
                callback_data=f"admpay:del_pos:{p['id']}",
            )
        ])
    rows.append([InlineKeyboardButton(text="➕ Добавить позицию", callback_data="admpay:add_pos")])
    rows.append([InlineKeyboardButton(text="🔄 Сбросить по умолчанию", callback_data="admpay:reset_pos")])
    rows.append([InlineKeyboardButton(text="◀️ Назад к оплате", callback_data="adm:payment")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Настройки реферальной системы (data/bot_config.json) ---

def referral_menu_text(cfg: dict[str, Any]) -> str:
    sys_on = bool(cfg.get("referral_enabled", True))
    levels = cfg.get("referral_levels", {})
    lines = [
        "👥 <b>Настройки 3-уровневой реферальной системы</b>\n",
        f"Система: <b>{'Включена ✅' if sys_on else 'Выключена ❌'}</b>\n",
    ]
    for lvl in ("1", "2", "3"):
        info = levels.get(lvl, {})
        on = "Вкл ✅" if info.get("enabled", False) else "Выкл ❌"
        pct = fmt_price(info.get("percent", 0))
        lines.append(f"• {lvl} уровень: <b>{on}</b> — <b>{pct}%</b> от покупки Premium")
    lines.append("\n<i>Вознаграждение начисляется на баланс пригласившего при покупке Premium.</i>")
    return "\n".join(lines)


def referral_menu_kb(cfg: dict[str, Any]):
    sys_on = bool(cfg.get("referral_enabled", True))
    levels = cfg.get("referral_levels", {})
    rows = [
        [InlineKeyboardButton(
            text=f"👥 Реферальная система: {'Вкл ✅' if sys_on else 'Выкл ❌'}",
            callback_data="admref:toggle_sys",
        )]
    ]
    for lvl in ("1", "2", "3"):
        info = levels.get(lvl, {})
        on = bool(info.get("enabled", False))
        pct = fmt_price(info.get("percent", 0))
        rows.append([
            InlineKeyboardButton(
                text=f"{lvl} ур.: {'Вкл ✅' if on else 'Выкл ❌'} ({pct}%)",
                callback_data=f"admref:toggle_lvl:{lvl}",
            ),
            InlineKeyboardButton(
                text=f"✏️ % ({lvl} ур.)",
                callback_data=f"admref:pct:{lvl}",
            ),
        ])
    rows.append([InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Карточка управления балансом ---

def balance_user_text(row) -> str:
    return (
        "💵 <b>Управление балансом пользователя</b>\n\n"
        f"Пользователь: {format_user_label(row['user_id'], row['user_name'], row['username'])}\n"
        f"Текущий баланс: <b>{fmt_price(row['balance'])} ₽</b>\n\n"
        "Выберите действие:"
    )


def balance_user_kb(uid: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="➕ Добавить", callback_data=f"admbal:add:{uid}"),
            InlineKeyboardButton(text="➖ Убавить", callback_data=f"admbal:sub:{uid}"),
            InlineKeyboardButton(text="📝 Присвоить", callback_data=f"admbal:set:{uid}"),
        ],
        [InlineKeyboardButton(text="🔍 Другой пользователь", callback_data="adm:balance")],
        [InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")],
    ])


# --- Хендлеры админ-панели ---

@router.message(Command("admin", "adm"))
async def admin_menu(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("⚙️ <b>Панель администратора</b>", reply_markup=admin_kb(), parse_mode="HTML")


@router.message(StateFilter(AdminState), Command("cancel"))
async def admin_cancel(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=admin_kb())


@router.callback_query(F.data.startswith("adm:"))
async def admin_action(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    action = call.data.split(":", 1)[1]
    if action == "back":
        await call.message.edit_text("⚙️ <b>Панель администратора</b>", reply_markup=admin_kb(), parse_mode="HTML")
    elif action == "settings":
        s = bot_config.all()
        await call.message.edit_text(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")
    elif action == "logging":
        s = bot_config.all()
        await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
    elif action == "payment":
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
    elif action == "referral":
        s = bot_config.all()
        await call.message.edit_text(referral_menu_text(s), reply_markup=referral_menu_kb(s), parse_mode="HTML")
    elif action == "stats":
        s = await db.stats()
        txt = (
            "📊 <b>Статистика пользователей</b>\n\n"
            f"Всего: <b>{s['total']}</b>\n"
            f"Сегодня: <b>{s['today']}</b>\n"
            f"За неделю: <b>{s['week']}</b>\n"
            f"За месяц: <b>{s['month']}</b>"
        )
        try:
            await call.message.edit_text(txt, reply_markup=admin_back_kb("adm:stats"), parse_mode="HTML")
        except Exception:
            pass
    elif action == "pay_stats":
        ps = await db.payment_stats()
        real_sum = float(ps.get("manual_sum", 0)) + float(ps.get("crypto_sum", 0))
        real_cnt = int(ps.get("manual_count", 0)) + int(ps.get("crypto_count", 0))
        txt = (
            "💰 <b>Статистика платежей</b>\n\n"
            f"<b>Всего оплачено заказов:</b> {ps['paid_count']} на <b>{fmt_price(ps['paid_sum'])} ₽</b>\n"
            f"• Реальными деньгами (карта + CryptoBot): {real_cnt} на <b>{fmt_price(real_sum)} ₽</b>\n\n"
            "<b>По периодам:</b>\n"
            f"• Сегодня: {ps['today_count']} шт. — <b>{fmt_price(ps['today_sum'])} ₽</b>\n"
            f"• За 7 дней: {ps['week_count']} шт. — <b>{fmt_price(ps['week_sum'])} ₽</b>\n"
            f"• За 30 дней: {ps['month_count']} шт. — <b>{fmt_price(ps['month_sum'])} ₽</b>\n\n"
            "<b>По способам оплаты:</b>\n"
            f"• 💳 Карта (ручная): {ps['manual_count']} шт. — <b>{fmt_price(ps['manual_sum'])} ₽</b>\n"
            f"• 💎 CryptoBot: {ps['crypto_count']} шт. — <b>{fmt_price(ps['crypto_sum'])} ₽</b>\n"
            f"• 💰 С баланса: {ps['balance_count']} шт. — <b>{fmt_price(ps['balance_sum'])} ₽</b>\n\n"
            "<b>Статус заявок / рефералы:</b>\n"
            f"• ⏳ Ожидают проверки (карта): <b>{ps.get('pending_manual', 0)}</b>\n"
            f"• ⏳ Неоплаченные счета CryptoBot: <b>{ps.get('pending_crypto', 0)}</b>\n"
            f"• ❌ Отклонённые заявки: <b>{ps.get('rejected_count', 0)}</b>\n"
            f"• 👥 Выплачено рефералам: <b>{fmt_price(ps.get('ref_sum', 0))} ₽</b>"
        )
        try:
            await call.message.edit_text(txt, reply_markup=admin_back_kb("adm:pay_stats"), parse_mode="HTML")
        except Exception:
            pass
    elif action == "balance":
        await state.set_state(AdminState.balance_user)
        await call.message.answer(
            "💵 <b>Управление балансом</b>\n\n"
            "Введите числовой Telegram ID пользователя или его @username (для отмены /cancel):",
            parse_mode="HTML",
        )
    elif action == "broadcast":
        await state.set_state(AdminState.broadcast)
        await call.message.answer(
            "📣 Отправьте сообщение для обычной рассылки (без кнопок ответа).\n"
            "Для отмены: /cancel"
        )
    elif action == "askall":
        await state.set_state(AdminState.askall)
        await call.message.answer(
            "💌 Введите анонимный вопрос, который получат все пользователи.\n"
            "У каждого будет кнопка «💬 Ответить» — ответы придут лично вам.\n\n"
            "Для отмены: /cancel"
        )
    elif action == "premium":
        await state.set_state(AdminState.premium_uid)
        await call.message.answer("Введите числовой Telegram ID пользователя для выдачи Premium.")
    elif action == "revoke":
        await state.set_state(AdminState.revoke_uid)
        await call.message.answer("Введите ID пользователя, у которого нужно снять Premium.")

    await call.answer()


# --- Настройки функций ---

@router.callback_query(F.data.startswith("admset:"))
async def admin_toggle_setting(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    item = call.data.split(":", 1)[1]
    if item == "visit":
        cur = bool(bot_config.get("notify_link_visit", True))
        s = await bot_config.set("notify_link_visit", not cur)
    elif item == "restore":
        cur = bool(bot_config.get("restore_enabled", True))
        s = await bot_config.set("restore_enabled", not cur)
    elif item == "delete_mode":
        cur = bot_config.get("delete_mode", "premium")
        idx = DELETE_MODE_CYCLE.index(cur) if cur in DELETE_MODE_CYCLE else 0
        next_mode = DELETE_MODE_CYCLE[(idx + 1) % len(DELETE_MODE_CYCLE)]
        s = await bot_config.set("delete_mode", next_mode)
    else:
        s = bot_config.all()

    try:
        await call.message.edit_text(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")
    except Exception:
        pass
    await call.answer("Настройка сохранена")


# --- Логирование ---

@router.callback_query(F.data.startswith("admlog:"))
async def admin_logging_actions(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    parts = call.data.split(":")
    action = parts[1]

    if action == "toggle":
        s = await bot_config.toggle_logging()
        await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
        await call.answer("Логирование переключено")
        return

    if action == "clear_chat":
        s = await bot_config.set_logging_chat_id(None)
        await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
        await call.answer("Чат сброшен — логи пойдут в ЛС админам")
        return

    if action == "set_chat":
        await state.set_state(AdminState.edit_log_chat)
        await call.message.answer(
            "💬 Отправьте числовой ID чата/канала для логов (например <code>-1001234567890</code>) "
            "или перешлите сюда сообщение из нужного канала/группы.\n\n"
            "Бот должен быть добавлен туда с правом отправки сообщений.\n"
            "Для сброса на ЛС админам отправьте <code>0</code> (или /cancel).",
            parse_mode="HTML",
        )
        await call.answer()
        return

    if action == "ev" and len(parts) > 2:
        event_key = parts[2]
        if event_key in LOG_EVENT_LABELS:
            s = await bot_config.toggle_log_event(event_key)
            await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
            await call.answer("Событие обновлено")
            return

    await call.answer()


@router.message(AdminState.edit_log_chat, ~F.text.startswith("/"))
async def save_log_chat(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    chat_id: int | None = None
    if message.forward_from_chat:
        chat_id = message.forward_from_chat.id
    else:
        raw = (message.text or "").strip()
        if raw == "0":
            s = await bot_config.set_logging_chat_id(None)
            await state.clear()
            await message.answer(
                "✅ Чат сброшен: логи будут приходить в ЛС админам.",
                reply_markup=logging_menu_kb(s),
            )
            return
        try:
            chat_id = int(raw)
        except ValueError:
            await message.answer("Введите числовой ID чата (например `-100...`), `0` для сброса или перешлите сообщение из канала.")
            return

    try:
        await message.bot.send_message(chat_id, "✅ Этот чат успешно подключён для логов бота.")
    except Exception as e:
        await message.answer(
            f"❌ Не удалось отправить тестовое сообщение в чат <code>{chat_id}</code> ({html.escape(str(e))}).\n"
            "Убедитесь, что бот добавлен в чат и имеет право писать.",
            parse_mode="HTML",
        )
        return

    s = await bot_config.set_logging_chat_id(chat_id)
    await state.clear()
    await message.answer(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")


# --- Управление балансом пользователей ---

@router.message(AdminState.balance_user, ~F.text.startswith("/"))
async def balance_find_user(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Введите ID пользователя или @username (или /cancel):")
        return

    row = None
    if raw.lstrip("-").isdigit():
        row = await db.get_user(int(raw))
    else:
        row = await db.get_user_by_username(raw)

    if not row:
        await message.answer("❌ Пользователь не найден в базе. Проверьте ID/@username и попробуйте снова (или /cancel):")
        return

    await state.clear()
    await message.answer(
        balance_user_text(row),
        reply_markup=balance_user_kb(row["user_id"]),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("admbal:"))
async def balance_choose_mode(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    parts = call.data.split(":")
    if len(parts) < 3:
        await call.answer("Некорректный запрос.", show_alert=True)
        return

    mode = parts[1]
    try:
        uid = int(parts[2])
    except ValueError:
        await call.answer("Некорректный ID.", show_alert=True)
        return

    if mode not in ("add", "sub", "set"):
        await call.answer("Неизвестный режим.", show_alert=True)
        return

    row = await db.get_user(uid)
    if not row:
        await call.answer("Пользователь не найден.", show_alert=True)
        return

    await state.set_state(AdminState.balance_amount)
    await state.update_data(bal_uid=uid, bal_mode=mode)

    cur = fmt_price(row["balance"])
    prompts = {
        "add": f"➕ Введите сумму в ₽, которую нужно <b>добавить</b> к балансу {uid} (сейчас: <b>{cur} ₽</b>):",
        "sub": f"➖ Введите сумму в ₽, на которую нужно <b>убавить</b> баланс {uid} (сейчас: <b>{cur} ₽</b>):",
        "set": f"📝 Введите новый баланс в ₽, который нужно <b>присвоить</b> пользователю {uid} (сейчас: <b>{cur} ₽</b>):",
    }
    await call.message.answer(prompts[mode] + "\n\nДля отмены: /cancel", parse_mode="HTML")
    await call.answer()


@router.message(AdminState.balance_amount, ~F.text.startswith("/"))
async def balance_apply_amount(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    data = await state.get_data()
    uid = data.get("bal_uid")
    mode = data.get("bal_mode")
    if not uid or mode not in ("add", "sub", "set"):
        await state.clear()
        await message.answer("Сессия истекла.", reply_markup=admin_kb())
        return

    try:
        amount = float((message.text or "").strip().replace(",", "."))
    except ValueError:
        await message.answer("Введите корректное число (например: 100 или 50.5):")
        return

    try:
        old_bal, new_bal = await db.adjust_balance(int(uid), mode, amount)
    except ValueError as e:
        await message.answer(f"❌ {e} Попробуйте ещё раз или /cancel:")
        return

    await state.clear()
    row = await db.get_user(int(uid))
    mode_names = {"add": "Добавление", "sub": "Списание", "set": "Присвоение"}
    await message.answer(
        f"✅ <b>{mode_names[mode]} баланса выполнено!</b>\n"
        f"Было: <b>{fmt_price(old_bal)} ₽</b> → Стало: <b>{fmt_price(new_bal)} ₽</b>\n\n"
        + (balance_user_text(row) if row else ""),
        reply_markup=balance_user_kb(int(uid)) if row else admin_kb(),
        parse_mode="HTML",
    )


# --- Подтверждение / отклонение ручной оплаты админом ---

@router.callback_query(F.data.startswith("adm_pay_ok:"))
async def adm_confirm_manual_payment(call: CallbackQuery, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        oid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный ID заказа.", show_alert=True)
        return

    order = await db.get_order(oid)
    if not order:
        await call.answer("Заказ не найден.", show_alert=True)
        return

    if not await db.mark_order_paid(oid, handled_by=call.from_user.id):
        await call.answer("Эта заявка уже обработана другим администратором.", show_alert=True)
        return

    try:
        await db.grant_premium(int(order["user_id"]), int(order["days"]))
    except ValueError as e:
        await call.answer(f"Ошибка выдачи Premium: {e}", show_alert=True)
        return

    await process_referral_payouts(call.bot, db, oid, int(order["user_id"]), float(order["price"]))

    buyer = await db.get_user(int(order["user_id"]))
    buyer_label = format_user_label(
        int(order["user_id"]),
        buyer["user_name"] if buyer else None,
        buyer["username"] if buyer else None,
    )
    await log_event(
        call.bot,
        "payment_manual",
        f"💳 <b>Новый платёж по карте #{oid}</b>\n"
        f"Покупатель: {buyer_label}\n"
        f"Тариф: <b>{order['days']} дн.</b>\n"
        f"Сумма: <b>{fmt_price(order['price'])} ₽</b>\n"
        f"Подтвердил: {format_user_label(call.from_user.id, call.from_user.full_name, call.from_user.username)}",
    )

    adm_tag = f"@{call.from_user.username}" if call.from_user.username else str(call.from_user.id)
    suffix = f"\n\n✅ <b>Подтверждено</b> ({html.escape(adm_tag)})"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=(call.message.caption or "") + suffix, parse_mode="HTML", reply_markup=None)
        else:
            await call.message.edit_text((call.message.text or "") + suffix, parse_mode="HTML", reply_markup=None)
    except Exception:
        pass

    try:
        await call.bot.send_message(
            int(order["user_id"]),
            f"🎉 <b>Оплата по заявке #{oid} подтверждена!</b>\n\n"
            f"Вам активирован Premium на <b>{order['days']} дн.</b> ⭐",
            parse_mode="HTML",
        )
    except Exception:
        pass

    await call.answer("Оплата подтверждена, Premium выдан!")


@router.callback_query(F.data.startswith("adm_pay_no:"))
async def adm_reject_manual_payment(call: CallbackQuery, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        oid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный ID заказа.", show_alert=True)
        return

    order = await db.get_order(oid)
    if not order:
        await call.answer("Заказ не найден.", show_alert=True)
        return

    if not await db.mark_order_status(oid, "rejected", handled_by=call.from_user.id):
        await call.answer("Эта заявка уже обработана.", show_alert=True)
        return

    adm_tag = f"@{call.from_user.username}" if call.from_user.username else str(call.from_user.id)
    suffix = f"\n\n❌ <b>Отклонено</b> ({html.escape(adm_tag)})"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=(call.message.caption or "") + suffix, parse_mode="HTML", reply_markup=None)
        else:
            await call.message.edit_text((call.message.text or "") + suffix, parse_mode="HTML", reply_markup=None)
    except Exception:
        pass

    try:
        await call.bot.send_message(
            int(order["user_id"]),
            f"❌ <b>Заявка #{oid} на оплату отклонена администратором.</b>\n"
            "Если это ошибка, проверьте реквизиты и создайте заявку заново.",
            parse_mode="HTML",
        )
    except Exception:
        pass

    await call.answer("Заявка отклонена")


# --- Управление оплатой и позициями ---

@router.callback_query(F.data.startswith("admpay:"))
async def adm_payment_actions(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    parts = call.data.split(":")
    action = parts[1]

    if action == "toggle_manual":
        cur = bool(payment_config.get("manual", {}).get("enabled", False))
        await payment_config.update_manual(enabled=not cur)
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_crypto":
        cur = bool(payment_config.get("cryptobot", {}).get("enabled", False))
        await payment_config.update_cryptobot(enabled=not cur)
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_testnet":
        cur = bool(payment_config.get("cryptobot", {}).get("testnet", False))
        await payment_config.update_cryptobot(testnet=not cur)
        await call.message.edit_reply_markup(reply_markup=crypto_edit_kb())
        await call.answer("Сеть переключена")
        return

    if action == "manual_menu":
        manual = payment_config.get("manual", {})
        txt = (
            "✏️ <b>Реквизиты ручной оплаты</b>\n\n"
            f"💳 Карта: <code>{html.escape(str(manual.get('card_number', '')))}</code>\n"
            f"🏦 Банк: <b>{html.escape(str(manual.get('bank_name', '')))}</b>\n"
            f"👤 Имя: <b>{html.escape(str(manual.get('recipient_name', '')))}</b>\n"
            f"💬 Комментарий: <i>{html.escape(str(manual.get('comment', '')))}</i>"
        )
        await call.message.edit_text(txt, reply_markup=manual_edit_kb(), parse_mode="HTML")
        await call.answer()
        return

    if action == "crypto_menu":
        token = payment_config.get_cryptobot_token()
        masked = f"{token[:6]}...{token[-4:]}" if len(token) > 12 else ("Задан" if token else "Не задан")
        txt = (
            "💎 <b>Настройки CryptoBot</b>\n\n"
            f"🔑 API Токен: <code>{html.escape(masked)}</code>\n"
            "Получить токен можно в @CryptoBot → Crypto Pay → Create App."
        )
        await call.message.edit_text(txt, reply_markup=crypto_edit_kb(), parse_mode="HTML")
        await call.answer()
        return

    if action == "positions":
        await call.message.edit_text(
            "📦 <b>Управление позициями (тарифами)</b>\n\nНажмите на позицию, чтобы удалить её, или добавьте новую:",
            reply_markup=positions_kb(),
            parse_mode="HTML",
        )
        await call.answer()
        return

    if action == "del_pos" and len(parts) > 2:
        await payment_config.remove_position(parts[2])
        await call.message.edit_reply_markup(reply_markup=positions_kb())
        await call.answer("Позиция удалена")
        return

    if action == "reset_pos":
        await payment_config.reset_positions()
        await call.message.edit_reply_markup(reply_markup=positions_kb())
        await call.answer("Позиции сброшены по умолчанию")
        return

    if action == "edit_card":
        await state.set_state(AdminState.edit_card)
        await call.message.answer("Введите новый номер карты (или /cancel):")
    elif action == "edit_bank":
        await state.set_state(AdminState.edit_bank)
        await call.message.answer("Введите название банка (или /cancel):")
    elif action == "edit_name":
        await state.set_state(AdminState.edit_name)
        await call.message.answer("Введите имя получателя (или /cancel):")
    elif action == "edit_comment":
        await state.set_state(AdminState.edit_comment)
        await call.message.answer("Введите новый комментарий/инструкцию к оплате (или /cancel):")
    elif action == "edit_crypto_token":
        await state.set_state(AdminState.edit_crypto_token)
        await call.message.answer("Отправьте API-токен CryptoBot (или /cancel):")
    elif action == "add_pos":
        await state.set_state(AdminState.add_pos_days)
        await call.message.answer("Введите количество дней Premium для новой позиции (целое число > 0, или /cancel):")

    await call.answer()


@router.message(AdminState.edit_card, ~F.text.startswith("/"))
async def save_card(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(card_number=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Номер карты обновлён.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_bank, ~F.text.startswith("/"))
async def save_bank(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(bank_name=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Банк обновлён.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_name, ~F.text.startswith("/"))
async def save_name(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(recipient_name=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Имя получателя обновлено.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_comment, ~F.text.startswith("/"))
async def save_comment(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(comment=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Комментарий обновлён.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_crypto_token, ~F.text.startswith("/"))
async def save_crypto_token(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_cryptobot(api_token=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ API токен CryptoBot сохранён в data/payment.json.", reply_markup=payment_menu_kb())


@router.message(AdminState.add_pos_days, ~F.text.startswith("/"))
async def add_pos_days(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        days = int((message.text or "").strip())
        if days <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите целое положительное число дней:")
        return
    await state.update_data(new_pos_days=days)
    await state.set_state(AdminState.add_pos_price)
    await message.answer("Введите цену в ₽ (например: 299 или 99.5):")


@router.message(AdminState.add_pos_price, ~F.text.startswith("/"))
async def add_pos_price(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        price = float((message.text or "").strip().replace(",", "."))
        if price <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите положительную цену в ₽:")
        return
    data = await state.get_data()
    days = int(data["new_pos_days"])
    await payment_config.add_position(days, price)
    await state.clear()
    await message.answer(
        f"✅ Добавлена позиция: <b>{days} дн. — {fmt_price(price)} ₽</b>",
        parse_mode="HTML",
        reply_markup=positions_kb(),
    )


# --- Управление реферальной системой ---

@router.callback_query(F.data.startswith("admref:"))
async def adm_referral_actions(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    parts = call.data.split(":")
    action = parts[1]

    if action == "toggle_sys":
        cur = bool(bot_config.get("referral_enabled", True))
        s = await bot_config.set("referral_enabled", not cur)
        await call.message.edit_text(referral_menu_text(s), reply_markup=referral_menu_kb(s), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_lvl" and len(parts) > 2:
        lvl = parts[2]
        s = await bot_config.toggle_referral_level(lvl)
        await call.message.edit_text(referral_menu_text(s), reply_markup=referral_menu_kb(s), parse_mode="HTML")
        await call.answer(f"Уровень {lvl} обновлён")
        return

    if action == "pct" and len(parts) > 2:
        lvl = parts[2]
        await state.set_state(AdminState.edit_ref_percent)
        await state.update_data(ref_level=lvl)
        await call.message.answer(f"Введите процент начисления для {lvl}-го уровня (например: 10 или 2.5, или /cancel):")
        await call.answer()
        return

    await call.answer()


@router.message(AdminState.edit_ref_percent, ~F.text.startswith("/"))
async def save_ref_percent(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        pct = float((message.text or "").strip().replace(",", "."))
        if not 0 <= pct <= 100:
            raise ValueError()
    except ValueError:
        await message.answer("Введите процент от 0 до 100:")
        return

    data = await state.get_data()
    lvl = str(data.get("ref_level", "1"))
    s = await bot_config.set_referral_percent(lvl, pct)
    await state.clear()
    await message.answer(
        referral_menu_text(s),
        parse_mode="HTML",
        reply_markup=referral_menu_kb(s),
    )


# --- Рассылка, массовый вопрос и ручное управление Premium ---

@router.message(AdminState.broadcast, ~F.text.startswith("/"))
async def do_broadcast(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    users = await db.all_user_ids()
    ok = bad = 0
    status = await message.answer(f"Начинаю рассылку для {len(users)} пользователей...")

    for uid in users:
        try:
            await message.bot.copy_message(
                chat_id=uid,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
            )
            ok += 1
            await asyncio.sleep(0.04)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await message.bot.copy_message(uid, message.chat.id, message.message_id)
                ok += 1
            except Exception:
                bad += 1
        except TelegramForbiddenError:
            bad += 1
        except Exception as e:
            logger.warning("Ошибка рассылки юзеру %s: %s", uid, e)
            bad += 1

    await status.edit_text(f"📣 Рассылка завершена!\n\nДоставлено: {ok}\nОшибок/заблокировали: {bad}")
    await state.clear()


@router.message(AdminState.askall, ~F.text.startswith("/"))
async def do_askall(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    admin_id = message.from_user.id
    users = [uid for uid in await db.all_user_ids() if uid != admin_id]
    ok = bad = 0
    status = await message.answer(f"💌 Отправляю анонимный вопрос {len(users)} пользователям...")
    content_type, text_content, file_id = extract_question_payload(message)

    for uid in users:
        try:
            if message.text:
                sent = await message.bot.send_message(
                    chat_id=uid,
                    text=f"💌 <b>Вам отправили новый вопрос!</b>\n\n{html.escape(message.text)}",
                    parse_mode="HTML",
                )
            else:
                caption_html = "💌 <b>Вам отправили новый вопрос!</b>"
                if message.caption:
                    caption_html += f"\n\n{html.escape(message.caption)}"
                sent = await message.bot.copy_message(
                    chat_id=uid,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=caption_html,
                    parse_mode="HTML",
                )

            qid = await db.add_delivered_question(
                sender_id=admin_id,
                recipient_id=uid,
                sender_message_id=message.message_id,
                question_message_id=sent.message_id,
                content_type=content_type,
                text_content=text_content,
                file_id=file_id,
            )
            await message.bot.edit_message_reply_markup(
                chat_id=uid,
                message_id=sent.message_id,
                reply_markup=question_kb(qid),
            )
            ok += 1
            await asyncio.sleep(0.04)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            bad += 1
        except TelegramForbiddenError:
            bad += 1
        except Exception as e:
            logger.warning("Ошибка отправки массового вопроса юзеру %s: %s", uid, e)
            bad += 1

    await status.edit_text(
        f"💌 Анонимный вопрос разослан!\n\nДоставлено: {ok}\nОшибок/заблокировали: {bad}"
    )
    await state.clear()


@router.message(AdminState.premium_uid, ~F.text.startswith("/"))
async def premium_uid(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Нужен числовой ID. Попробуйте ещё раз или /cancel:")
        return

    await state.update_data(premium_uid=uid)
    await state.set_state(AdminState.premium_days)
    await message.answer("На сколько дней выдать Premium? Введите положительное число.")


@router.message(AdminState.premium_days, ~F.text.startswith("/"))
async def premium_days(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    try:
        days = int(message.text.strip())
        if days <= 0:
            raise ValueError()
    except (ValueError, AttributeError):
        await message.answer("Введите целое положительное число дней.")
        return

    data = await state.get_data()
    try:
        await db.grant_premium(data["premium_uid"], days)
        await message.answer(f"Premium успешно выдан пользователю {data['premium_uid']} на {days} дней.")
    except ValueError as e:
        await message.answer(f"Ошибка: {e}")

    await state.clear()


@router.message(AdminState.revoke_uid, ~F.text.startswith("/"))
async def revoke_premium(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Нужен числовой ID.")
        return

    await db.revoke_premium(uid)
    await message.answer(f"Premium для пользователя {uid} снят.")
    await state.clear()
