from urllib.parse import quote

from aiogram.types import (
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestUsers,
    ReplyKeyboardMarkup,
)

from Payment.common import fmt_price


from config import bot_config  

def main_kb(link: str, user_id: int | None = None):
    share_text = "Задай мне анонимный вопрос! Отвечу честно 👇"
    share_url = f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}"
    rows = [
        [InlineKeyboardButton(text="💌 Отправить сообщение", callback_data="send_msg")],
        [InlineKeyboardButton(text="🔗 Скопировать ссылку", copy_text=CopyTextButton(text=link))],
        [InlineKeyboardButton(text="📤 Поделиться ссылкой", url=share_url)],
    ]
    if bot_config.get("rating_enabled", True):
        rows.append([InlineKeyboardButton(text="🏆 Рейтинг", callback_data="rating")])
    rows += [
        [InlineKeyboardButton(text="❓ Как получить вопросы?", callback_data="how")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)

def profile_kb():
    rows = [[InlineKeyboardButton(text="⭐ Купить Premium", callback_data="buy_premium")]]
    if bot_config.get("referral_button_enabled", True):
        rows.append([InlineKeyboardButton(text="👥 Реферальная система", callback_data="referral_info")])
    if bot_config.get("rating_enabled", True):
    	rows.append([InlineKeyboardButton(text="⚙️ Приватность в рейтинге", callback_data="privacy_menu")])
    rows += [
        [InlineKeyboardButton(text="✏️ Изменить ссылку", callback_data="change_link")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)
    
    
def select_recipient_reply_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text="Выбрать пользователя",
                    request_users=KeyboardButtonRequestUsers(
                        request_id=1,
                        user_is_bot=False,
                        max_quantity=1,
                        request_name=True,
                        request_username=True,
                    ),
                )
            ],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def home_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")
    ]])


def privacy_kb(hide_from_rating: bool, hide_exact: bool):
    hfr = "Вкл ✅" if hide_from_rating else "Выкл ❌"
    he = "Вкл ✅" if hide_exact else "Выкл ❌"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"🙈 Скрыть меня из рейтинга: {hfr}",
            callback_data="privacy_toggle_hide",
        )],
        [InlineKeyboardButton(
            text=f"🕶 Скрывать моё имя в рейтинге: {he}",
            callback_data="privacy_toggle_exact",
        )],
        [InlineKeyboardButton(text="◀️ Назад в профиль", callback_data="profile")],
    ])


def link_change_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎲 Случайная ссылка", callback_data="change_link_random")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


def question_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💬 Ответить", callback_data=f"reply:{qid}"),
            InlineKeyboardButton(text="🔓 Открыть автора", callback_data=f"reveal:{qid}"),
        ],
        [
            InlineKeyboardButton(text="🚩 Пожаловаться", callback_data=f"report:{qid}"),
        ],
    ])


def revealed_kb(qid: int, author_url: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Профиль автора", url=author_url)],
        [InlineKeyboardButton(text="💬 Ответить", callback_data=f"reply:{qid}")],
        [InlineKeyboardButton(text="🔒 Скрыть информацию", callback_data=f"hide:{qid}")],
        [InlineKeyboardButton(text="🚩 Пожаловаться", callback_data=f"report:{qid}")],
    ])


def again_kb(link: str):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❓ Задать ещё вопрос", url=link)
    ]])


def sender_delete_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_ask:{qid}")
    ]])


def sender_confirm_delete_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"del_yes:{qid}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"del_no:{qid}"),
    ]])


def recipient_restore_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="♻️ Восстановить", callback_data=f"restore:{qid}")
    ]])


def invite_kb(invite_link: str):
    share_text = "Тебе пришло анонимное сообщение! Запусти бота, чтобы прочитать его 💌"
    share_url = f"https://t.me/share/url?url={quote(invite_link)}&text={quote(share_text)}"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Скопировать приглашение", copy_text=CopyTextButton(text=invite_link))],
        [InlineKeyboardButton(text="📤 Отправить другу", url=share_url)],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


def referral_info_kb(link: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Скопировать ссылку", copy_text=CopyTextButton(text=link))],
        [InlineKeyboardButton(text="◀️ Назад в профиль", callback_data="profile")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


# --- Открытие автора: «нет средств» и «купить из контекста вопроса» ---

def reveal_pay_kb(qid: int, price: str):
    """Когда нет ни кредитов, ни баланса на открытие автора.

    ВАЖНО: ведём в reveal_buy (а не buy_premium), чтобы не затереть сообщение вопроса.
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"⭐ Купить Premium", callback_data=f"reveal_buy:{qid}")],
        [InlineKeyboardButton(text="◀️ Назад к вопросу", callback_data=f"back_to_q:{qid}")],
    ])


def reveal_buy_kb(qid: int, positions: list[dict]):
    """Тарифы Premium из контекста вопроса. Оплата — в существующих pay_*."""
    rows = []
    for pos in positions:
        rows.append([InlineKeyboardButton(
            text=f"⭐ {pos['days']} дн. — {fmt_price(pos['price'])} ₽",
            callback_data=f"reveal_buy_pos:{qid}:{pos['id']}",
        )])
    rows.append([InlineKeyboardButton(text="◀️ Назад к вопросу", callback_data=f"back_to_q:{qid}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def reveal_buy_method_kb(qid: int, pos_id: str, methods: list[tuple[str, str]]):
    """methods: список (label, callback_data). Плюс всегда «Назад к тарифам» и «К вопросу»."""
    rows = [[InlineKeyboardButton(text=label, callback_data=cb)] for label, cb in methods]
    rows.append([InlineKeyboardButton(text="◀️ К тарифам", callback_data=f"reveal_buy:{qid}")])
    rows.append([InlineKeyboardButton(text="◀️ Назад к вопросу", callback_data=f"back_to_q:{qid}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def complaint_confirm_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить жалобу", callback_data=f"report_confirm:{qid}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"back_to_q:{qid}")],
    ])


def complaint_actions_kb(cid: int, sender_id: int, recipient_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"🚫 Заблокировать {sender_id} → {recipient_id}",
            callback_data=f"cmp_block:{cid}",
        )],
        [InlineKeyboardButton(
            text=f"⛔ Забанить {sender_id} в боте",
            callback_data=f"cmp_ban:{cid}",
        )],
        [InlineKeyboardButton(text="❌ Отклонить жалобу", callback_data=f"cmp_reject:{cid}")],
    ])


# --- Рейтинг ---

RATING_PERIODS = [
    ("day", "📅 День"),
    ("week", "📆 Неделя"),
    ("month", "🗓 Месяц"),
    ("all", "🏆 Всё время"),
]

RATING_KINDS = [
    ("received", "🥇 Получено сообщений"),
    ("sent", "🥈 Отправлено сообщений"),
    ("invited", "🥉 Приглашено друзей"),
    ("replies", "💬 Ответов"),
]


def rating_kb(period: str = "all", kind: str = "received"):
    period_row = []
    for p_id, p_label in RATING_PERIODS:
        prefix = "• " if p_id == period else ""
        period_row.append(InlineKeyboardButton(
            text=f"{prefix}{p_label}",
            callback_data=f"rating:{p_id}:{kind}",
        ))
    kind_rows = []
    for k_id, k_label in RATING_KINDS:
        prefix = "• " if k_id == kind else ""
        kind_rows.append([InlineKeyboardButton(
            text=f"{prefix}{k_label}",
            callback_data=f"rating:{period}:{k_id}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=[
        period_row,
        *kind_rows,
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])