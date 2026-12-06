import html
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import payment_config
from Payment.common import fmt_price, format_user_label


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
    "payment_yookassa": "🏦 Новый платёж ЮKassa",
}


# --- Главное меню ---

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


# --- Настройки функций ---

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


# --- Логирование ---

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


# --- Оплата и позиции ---

def payment_menu_kb():
    cfg = payment_config.all()
    m_on = bool(cfg.get("manual", {}).get("enabled", False))
    c_on = bool(cfg.get("cryptobot", {}).get("enabled", False))
    yk_on = bool(cfg.get("yookassa", {}).get("enabled", False))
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
        [InlineKeyboardButton(
            text=f"🏦 ЮKassa: {'Вкл ✅' if yk_on else 'Выкл ❌'}",
            callback_data="admpay:toggle_yookassa",
        )],
        [InlineKeyboardButton(text="🔑 Настройки ЮKassa", callback_data="admpay:yookassa_menu")],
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


def yookassa_edit_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏪 Указать / сменить Shop ID", callback_data="admpay:edit_yk_shop")],
        [InlineKeyboardButton(text="🔑 Указать / сменить Secret Key", callback_data="admpay:edit_yk_secret")],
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


# --- Реферальная система ---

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


# --- Управление балансом ---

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