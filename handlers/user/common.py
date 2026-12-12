import html
import re
from urllib.parse import quote

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    CopyTextButton,
    Message,
)
from aiogram.fsm.state import State, StatesGroup

from config import bot_config
from emojis import tg_emoji
from keyboard.user_kb import question_kb, sender_delete_kb

MAX_CAPTION_LEN = 1024

AUTHOR_MARKER = f"\n\n{tg_emoji('user', '👤')} Автор вопроса:"
AUTHOR_MARKER_PLAIN = "\n\n👤 Автор вопроса:"

AUTHOR_BLOCK_RE = re.compile(
    r'(?:\n\s*)+(?:<tg-emoji[^>]*>.*?</tg-emoji>|[^\w\s]*)?\s*Автор вопроса:.*$',
    re.DOTALL | re.IGNORECASE,
)


class SendMsgState(StatesGroup):
    waiting_recipient = State()


class AskState(StatesGroup):
    question = State()


class ReplyState(StatesGroup):
    answer = State()


class ChangeLinkState(StatesGroup):
    custom_token = State()


# --- payload / caption helpers ---

def supports_caption(message: Message) -> bool:
    return bool(
        message.photo
        or message.video
        or message.animation
        or message.document
        or message.audio
        or message.voice
    )


def extract_question_payload(message: Message) -> tuple[str, str | None, str | None]:
    if message.text:
        return "text", message.text, None
    if message.photo:
        return "photo", message.caption, message.photo[-1].file_id
    if message.video:
        return "video", message.caption, message.video.file_id
    if message.animation:
        return "animation", message.caption, message.animation.file_id
    if message.document:
        return "document", message.caption, message.document.file_id
    if message.audio:
        return "audio", message.caption, message.audio.file_id
    if message.voice:
        return "voice", message.caption, message.voice.file_id
    if message.sticker:
        return "sticker", None, message.sticker.file_id
    if message.video_note:
        return "video_note", None, message.video_note.file_id
    return "other", message.caption, None


def build_labeled_caption(plain_header: str, html_header: str, raw_caption: str | None) -> str | None:
    if not raw_caption:
        return html_header
    if len(plain_header) + 2 + len(raw_caption) > MAX_CAPTION_LEN:
        return None
    return f"{html_header}\n\n{html.escape(raw_caption)}"


def strip_author_block(text: str) -> str:
    return AUTHOR_BLOCK_RE.sub("", text).rstrip()


# --- user link / banned ---

async def user_link(bot, db, user_id: int) -> str:
    row = await db.get_user(user_id)
    if row is None:
        raise ValueError(f"Пользователь {user_id} не найден в базе данных")
    me = await bot.get_me()
    return f"https://t.me/{me.username}?start={row['link_token']}"


_BANNED_NOTIFIED: set[int] = set()


async def notify_if_banned(obj, db) -> bool:
    """Если пользователь забанен — уведомляем (1 раз за процесс) и возвращаем True."""
    uid = obj.from_user.id
    if not await db.is_banned(uid):
        return False
    if uid not in _BANNED_NOTIFIED:
        _BANNED_NOTIFIED.add(uid)
        try:
            await obj.bot.send_message(
                uid,
                "⛔ <b>Вы заблокированы в этом боте.</b>\n\n"
                "Вы больше не можете пользоваться ботом.\n"
                "Если считаете это ошибкой — свяжитесь с администрацией.",
                parse_mode="HTML",
            )
        except Exception:
            pass
    return True


# --- отправка одного вопроса получателю (используется и в askall, и в restore) ---

async def send_stored_question_to_recipient(
    bot,
    recipient_id: int,
    content_type: str,
    text_content: str | None,
    file_id: str | None,
    qid: int | None = None,
) -> tuple[int, int | None]:
    rec_plain = f'''{tg_emoji('mail', '💌')} Вам отправили новый вопрос!'''
    rec_html = f'''{tg_emoji('mail', '💌')} <b>Вам отправили новый вопрос!</b>'''
    markup = question_kb(qid) if qid is not None else None

    if content_type == "text":
        sent = await bot.send_message(
            recipient_id,
            f"{rec_html}\n\n{html.escape(text_content or '')}",
            parse_mode="HTML",
            reply_markup=markup,
        )
        return sent.message_id, None

    caption_types = {
        "photo": bot.send_photo,
        "video": bot.send_video,
        "animation": bot.send_animation,
        "document": bot.send_document,
        "audio": bot.send_audio,
        "voice": bot.send_voice,
    }

    if content_type in caption_types and file_id:
        caption = build_labeled_caption(rec_plain, rec_html, text_content)
        sender_fn = caption_types[content_type]
        if caption is not None:
            sent = await sender_fn(
                recipient_id, file_id, caption=caption, parse_mode="HTML", reply_markup=markup,
            )
            return sent.message_id, None
        notice = await bot.send_message(recipient_id, rec_html, parse_mode="HTML")
        sent = await sender_fn(
            recipient_id, file_id,
            caption=html.escape(text_content) if text_content else None,
            parse_mode="HTML" if text_content else None,
            reply_to_message_id=notice.message_id,
            reply_markup=markup,
        )
        return sent.message_id, notice.message_id

    notice = await bot.send_message(recipient_id, rec_html, parse_mode="HTML")
    if content_type == "sticker" and file_id:
        sent = await bot.send_sticker(recipient_id, file_id, reply_to_message_id=notice.message_id, reply_markup=markup)
    elif content_type == "video_note" and file_id:
        sent = await bot.send_video_note(recipient_id, file_id, reply_to_message_id=notice.message_id, reply_markup=markup)
    else:
        sent = await bot.send_message(
            recipient_id,
            html.escape(text_content or "[Медиасообщение]"),
            parse_mode="HTML",
            reply_to_message_id=notice.message_id,
            reply_markup=markup,
        )
    return sent.message_id, notice.message_id


async def send_sender_confirmation(
    message: Message,
    snd_html: str,
    snd_plain: str,
    del_markup: InlineKeyboardMarkup | None = None,
) -> int:
    if message.text:
        confirm = await message.answer(
            f"{snd_html}\n\n{html.escape(message.text)}",
            parse_mode="HTML",
            reply_markup=del_markup,
        )
        return confirm.message_id
    if supports_caption(message):
        sender_caption = build_labeled_caption(snd_plain, snd_html, message.caption)
        if sender_caption is not None:
            confirm = await message.bot.copy_message(
                chat_id=message.chat.id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                caption=sender_caption,
                parse_mode="HTML",
                reply_markup=del_markup,
            )
            return confirm.message_id
        media_copy = await message.bot.copy_message(
            chat_id=message.chat.id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        confirm = await message.answer(
            f"{snd_html}\n\n<i>Медиасообщение с текстом отправлено.</i>",
            parse_mode="HTML",
            reply_to_message_id=media_copy.message_id,
            reply_markup=del_markup,
        )
        return confirm.message_id

    media_copy = await message.bot.copy_message(
        chat_id=message.chat.id,
        from_chat_id=message.chat.id,
        message_id=message.message_id,
    )
    confirm = await message.answer(
        snd_html,
        parse_mode="HTML",
        reply_to_message_id=media_copy.message_id,
        reply_markup=del_markup,
    )
    return confirm.message_id