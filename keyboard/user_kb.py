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


def main_kb(link: str, user_id: int | None = None):
    share_text = "Задай мне анонимный вопрос! Отвечу честно 👇"
    share_url = f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}"
    rows = [
        [InlineKeyboardButton(text="💌 Отправить сообщение", callback_data="send_msg")],
        [InlineKeyboardButton(text="🔗 Скопировать ссылку", copy_text=CopyTextButton(text=link))],
        [InlineKeyboardButton(text="📤 Поделиться ссылкой", url=share_url)],
        [InlineKeyboardButton(text="❓ Как получить вопросы?", callback_data="how")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile")],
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


def profile_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭐ Купить Premium", callback_data="buy_premium")],
        [InlineKeyboardButton(text="👥 Реферальная система", callback_data="referral_info")],
        [InlineKeyboardButton(text="✏️ Изменить ссылку", callback_data="change_link")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


def link_change_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎲 Случайная ссылка", callback_data="change_link_random")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


def question_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="💬 Ответить", callback_data=f"reply:{qid}"),
        InlineKeyboardButton(text="🕵 Кто это?", callback_data=f"who:{qid}"),
    ]])


def revealed_kb(qid: int, author_url: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Профиль автора", url=author_url)],
        [InlineKeyboardButton(text="💬 Ответить", callback_data=f"reply:{qid}")],
        [InlineKeyboardButton(text="🔒 Скрыть информацию", callback_data=f"hide:{qid}")],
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