import asyncio
import copy
import json
import os
import secrets
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")

DB_PATH = os.getenv("DB_PATH", "data/db.db")
BOT_CONFIG_PATH = os.getenv("BOT_CONFIG_PATH", "data/bot_config.json")
PAYMENT_CONFIG_PATH = os.getenv("PAYMENT_CONFIG_PATH", "data/payment.json")

ENV_CRYPTOBOT_TOKEN = os.getenv("CRYPTOBOT_TOKEN", "") or os.getenv("CRYPTO_PAY_TOKEN", "")

ENV_YOOKASSA_SHOP_ID = os.getenv("YOOKASSA_SHOP_ID", "")
ENV_YOOKASSA_SECRET_KEY = os.getenv("YOOKASSA_SECRET_KEY", "")

ADMIN_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_IDS", "").split(",")
    if value.strip().isdigit()
}

if not BOT_TOKEN:
    raise RuntimeError("Укажите BOT_TOKEN в файле .env")




DEFAULT_BOT_CONFIG: dict[str, Any] = {
    "notify_link_visit": True,
    "delete_mode": "premium",    # "off" / "all" / "premium" / "admin"
    "restore_enabled": True,
    "referral_enabled": True,
    # Жалобы и открытие автора
    "complaints_enabled": True,
    "complaints_chat_id": None,
    "reveal_price": 10.0,
    "reveal_free_quota": 3,
    # Рейтинг
    "rating_notify_enabled": True,
    "rating_notify_period": "day",   # "day" / "week" / "month" / "all"
    "rating_enabled": True,
    "referral_button_enabled": True,
    "referral_levels": {
        "1": {"enabled": True, "percent": 15.0},
        "2": {"enabled": True, "percent": 5.0},
        "3": {"enabled": True, "percent": 2.0},
    },
    "logging": {
        "enabled": False,
        "chat_id": None,
        "events": {
            "new_user": True,
            "new_message": True,
            "new_reply": True,
            "new_complaint": True,
            "payment_manual": True,
            "payment_cryptobot": True,
            "payment_yookassa": True,
            "payment_stars": True,
        },
    },
}

DEFAULT_POSITIONS: list[dict[str, Any]] = [
    {"id": "p1", "days": 1, "price": 29},
    {"id": "p2", "days": 7, "price": 99},
    {"id": "p3", "days": 14, "price": 169},
    {"id": "p4", "days": 30, "price": 279},
]

DEFAULT_PAYMENT_CONFIG: dict[str, Any] = {
    "positions": copy.deepcopy(DEFAULT_POSITIONS),
    "manual": {
        "enabled": True,
        "card_number": "0000 0000 0000 0000",
        "bank_name": "Не указан",
        "recipient_name": "Не указано",
        "comment": "Переведите точную сумму и отправьте скриншот чека (или нажмите «Отправить без чека»).",
    },
    "cryptobot": {
        "enabled": False,
        "api_token": ENV_CRYPTOBOT_TOKEN,
        "testnet": False,
    },
    "yookassa": {
        "enabled": False,
        "shop_id": ENV_YOOKASSA_SHOP_ID,
        "secret_key": ENV_YOOKASSA_SECRET_KEY,
    },
    "stars": {
        "enabled": True,
        "stars_per_rub": 1.0,
    },
}


class JsonConfigBase:
    def __init__(self, path: str | Path, defaults: dict[str, Any]):
        self.path = Path(path)
        self.defaults = defaults
        self._lock = asyncio.Lock()
        self._ensure_file()

    def _merge_defaults(self, raw: Any) -> dict[str, Any]:
        merged = copy.deepcopy(self.defaults)
        if not isinstance(raw, dict):
            return merged
        for k, v in raw.items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                sub = copy.deepcopy(merged[k])
                for sk, sv in v.items():
                    if isinstance(sv, dict) and isinstance(sub.get(sk), dict):
                        sub2 = copy.deepcopy(sub[sk])
                        sub2.update(sv)
                        sub[sk] = sub2
                    else:
                        sub[sk] = sv
                merged[k] = sub
            else:
                merged[k] = v
        return merged

    def _ensure_file(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write_sync(copy.deepcopy(self.defaults))
            return
        try:
            with self.path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, json.JSONDecodeError):
            raw = {}
        merged = self._merge_defaults(raw)
        if merged != raw:
            self._write_sync(merged)

    def _read_sync(self) -> dict[str, Any]:
        if not self.path.exists():
            return copy.deepcopy(self.defaults)
        try:
            with self.path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            return self._merge_defaults(raw)
        except (OSError, json.JSONDecodeError):
            return copy.deepcopy(self.defaults)

    def _write_sync(self, data: dict[str, Any]):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def all(self) -> dict[str, Any]:
        return self._read_sync()

    def get(self, key: str, default: Any = None) -> Any:
        data = self._read_sync()
        return data.get(key, self.defaults.get(key, default))


class BotConfig(JsonConfigBase):
    def __init__(self, path: str | Path):
        super().__init__(path, DEFAULT_BOT_CONFIG)

    async def set(self, key: str, value: Any) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            data[key] = value
            self._write_sync(data)
            return data

    async def toggle_referral_level(self, level: str) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            levels = data.setdefault("referral_levels", copy.deepcopy(DEFAULT_BOT_CONFIG["referral_levels"]))
            lvl = levels.setdefault(str(level), {"enabled": True, "percent": 0.0})
            lvl["enabled"] = not bool(lvl.get("enabled", True))
            self._write_sync(data)
            return data

    async def set_referral_percent(self, level: str, percent: float) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            levels = data.setdefault("referral_levels", copy.deepcopy(DEFAULT_BOT_CONFIG["referral_levels"]))
            lvl = levels.setdefault(str(level), {"enabled": True, "percent": 0.0})
            lvl["percent"] = round(float(percent), 2)
            self._write_sync(data)
            return data

    async def toggle_logging(self) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            log_cfg = data.setdefault("logging", copy.deepcopy(DEFAULT_BOT_CONFIG["logging"]))
            log_cfg["enabled"] = not bool(log_cfg.get("enabled", False))
            self._write_sync(data)
            return data

    async def set_logging_chat_id(self, chat_id: int | None) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            log_cfg = data.setdefault("logging", copy.deepcopy(DEFAULT_BOT_CONFIG["logging"]))
            log_cfg["chat_id"] = chat_id
            self._write_sync(data)
            return data

    async def toggle_log_event(self, event_key: str) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            log_cfg = data.setdefault("logging", copy.deepcopy(DEFAULT_BOT_CONFIG["logging"]))
            events = log_cfg.setdefault("events", copy.deepcopy(DEFAULT_BOT_CONFIG["logging"]["events"]))
            events[event_key] = not bool(events.get(event_key, True))
            self._write_sync(data)
            return data

    async def set_complaints_chat_id(self, chat_id: int | None) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            data["complaints_chat_id"] = chat_id
            self._write_sync(data)
            return data


class PaymentConfig(JsonConfigBase):
    def __init__(self, path: str | Path):
        super().__init__(path, DEFAULT_PAYMENT_CONFIG)

    async def update_stars(self, **kwargs) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            st = data.setdefault("stars", copy.deepcopy(DEFAULT_PAYMENT_CONFIG["stars"]))
            st.update(kwargs)
            self._write_sync(data)
            return data

    def get_positions(self) -> list[dict[str, Any]]:
        data = self._read_sync()
        positions = data.get("positions", [])
        return sorted(positions, key=lambda x: (int(x.get("days", 0)), float(x.get("price", 0))))

    def get_position(self, pos_id: str) -> dict[str, Any] | None:
        for p in self.get_positions():
            if str(p.get("id")) == str(pos_id):
                return p
        return None

    async def add_position(self, days: int, price: float) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            positions = data.setdefault("positions", [])
            pid = f"p_{secrets.token_hex(3)}"
            clean_price = int(price) if float(price).is_integer() else round(float(price), 2)
            positions.append({"id": pid, "days": int(days), "price": clean_price})
            self._write_sync(data)
            return data

    async def remove_position(self, pos_id: str) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            data["positions"] = [
                p for p in data.get("positions", []) if str(p.get("id")) != str(pos_id)
            ]
            self._write_sync(data)
            return data

    async def reset_positions(self) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            data["positions"] = copy.deepcopy(DEFAULT_POSITIONS)
            self._write_sync(data)
            return data

    async def update_manual(self, **kwargs) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            manual = data.setdefault("manual", copy.deepcopy(DEFAULT_PAYMENT_CONFIG["manual"]))
            manual.update(kwargs)
            self._write_sync(data)
            return data

    async def update_cryptobot(self, **kwargs) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            cb = data.setdefault("cryptobot", copy.deepcopy(DEFAULT_PAYMENT_CONFIG["cryptobot"]))
            cb.update(kwargs)
            self._write_sync(data)
            return data

    async def update_yookassa(self, **kwargs) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            yk = data.setdefault("yookassa", copy.deepcopy(DEFAULT_PAYMENT_CONFIG["yookassa"]))
            yk.update(kwargs)
            self._write_sync(data)
            return data

    def get_cryptobot_token(self) -> str:
        cb = self.get("cryptobot", {})
        return (cb.get("api_token") or ENV_CRYPTOBOT_TOKEN or "").strip()

    def get_yookassa_creds(self) -> tuple[str, str]:
        yk = self.get("yookassa", {})
        shop_id = (yk.get("shop_id") or ENV_YOOKASSA_SHOP_ID or "").strip()
        secret_key = (yk.get("secret_key") or ENV_YOOKASSA_SECRET_KEY or "").strip()
        return shop_id, secret_key


bot_config = BotConfig(BOT_CONFIG_PATH)
payment_config = PaymentConfig(PAYMENT_CONFIG_PATH)