import asyncio
import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "data/db.db")
BOT_CONFIG_PATH = os.getenv("BOT_CONFIG_PATH", "data/bot_config.json")

ADMIN_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_IDS", "").split(",")
    if value.strip().isdigit()
}

if not BOT_TOKEN:
    raise RuntimeError("Укажите BOT_TOKEN в файле .env")

DEFAULT_BOT_CONFIG: dict[str, Any] = {
    "notify_link_visit": True,   # Уведомление "Кто-то перешёл по твоей ссылке!"
    "delete_mode": "premium",    # "off" / "all" / "premium" / "admin"
    "restore_enabled": True,     # Восстановление удалённых вопросов получателем (только Premium)
}


class BotConfig:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = asyncio.Lock()
        self._ensure_file()

    def _ensure_file(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write_sync(dict(DEFAULT_BOT_CONFIG))
            return
        data = self._read_sync()
        changed = False
        for key, value in DEFAULT_BOT_CONFIG.items():
            if key not in data:
                data[key] = value
                changed = True
        if changed:
            self._write_sync(data)

    def _read_sync(self) -> dict[str, Any]:
        if not self.path.exists():
            return dict(DEFAULT_BOT_CONFIG)
        try:
            with self.path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                merged = dict(DEFAULT_BOT_CONFIG)
                merged.update(raw)
                return merged
        except (OSError, json.JSONDecodeError):
            pass
        return dict(DEFAULT_BOT_CONFIG)

    def _write_sync(self, data: dict[str, Any]):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def all(self) -> dict[str, Any]:
        return self._read_sync()

    def get(self, key: str, default: Any = None) -> Any:
        data = self._read_sync()
        return data.get(key, DEFAULT_BOT_CONFIG.get(key, default))

    async def set(self, key: str, value: Any) -> dict[str, Any]:
        async with self._lock:
            data = self._read_sync()
            data[key] = value
            self._write_sync(data)
            return data


bot_config = BotConfig(BOT_CONFIG_PATH)
