import logging
from datetime import datetime, timezone

from config import bot_config

logger = logging.getLogger(__name__)

# (uid, kind) -> date последнего уведомления о рейтинге
_RATING_NOTIFY: dict[tuple[int, str], str] = {}


async def maybe_notify_rating(obj, db, uid: int, kind: str):
    if not bool(bot_config.get("rating_notify_enabled", True)):
        return
    period = str(bot_config.get("rating_notify_period", "day"))
    today = datetime.now(timezone.utc).date().isoformat()
    key = (uid, kind)
    if _RATING_NOTIFY.get(key) == today:
        return
    try:
        rank, value = await db.get_top_rank_and_value(uid, kind, period=period, top=10)
    except Exception:
        return
    if rank is None:
        return
    _RATING_NOTIFY[key] = today
    kind_titles = {
        "received": "полученных сообщений",
        "sent": "отправленных сообщений",
        "replies": "ответов",
        "invited": "приглашённых друзей",
        "balance": "баланса",
    }
    period_titles = {"day": "за день", "week": "за неделю", "month": "за месяц", "all": "за всё время"}
    title = kind_titles.get(kind, kind)
    ptitle = period_titles.get(period, period)
    try:
        await obj.bot.send_message(
            uid,
            f"🏆 <b>Ты в топ-10!</b>\n\n"
            f"Ты занимаешь <b>{rank} место</b> по количеству {title} {ptitle}.\n"
            f"Продолжай в том же духе! 🔥",
            parse_mode="HTML",
        )
    except Exception:
        pass