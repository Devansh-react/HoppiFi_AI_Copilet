import json
import socket
import time
from typing import Any
from urllib.parse import urlparse

from redis.asyncio import Redis

from app.core.config import get_settings


class CacheService:
    def __init__(self) -> None:
        self._redis: Redis | None = None
        self._redis_disabled_until = 0.0
        self._local: dict[str, tuple[float | None, str]] = {}

    async def redis(self) -> Redis | None:
        if self._redis_disabled_until > time.time():
            return None
        if self._redis is None:
            try:
                redis_url = get_settings().redis_url
                parsed = urlparse(redis_url)
                with socket.create_connection((parsed.hostname or "localhost", parsed.port or 6379), timeout=0.25):
                    pass
                self._redis = Redis.from_url(redis_url, decode_responses=True)
                await self._redis.ping()
            except Exception:
                self._redis = None
                self._redis_disabled_until = time.time() + 30
        return self._redis

    async def get_json(self, key: str) -> Any | None:
        client = await self.redis()
        if client:
            value = await client.get(key)
            return json.loads(value) if value else None
        expires_at, value = self._local.get(key, (0, ""))
        if not value or (expires_at and expires_at < time.time()):
            self._local.pop(key, None)
            return None
        return json.loads(value)

    async def set_json(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        encoded = json.dumps(value, default=str)
        client = await self.redis()
        if client:
            await client.set(key, encoded, ex=ttl_seconds)
            return
        expires_at = time.time() + ttl_seconds if ttl_seconds else None
        self._local[key] = (expires_at, encoded)

    async def delete(self, *keys: str) -> None:
        client = await self.redis()
        if client and keys:
            await client.delete(*keys)
        for key in keys:
            self._local.pop(key, None)

    async def acquire_lock(self, key: str, ttl_seconds: int) -> bool:
        client = await self.redis()
        if client:
            return bool(await client.set(key, "1", ex=ttl_seconds, nx=True))
        if await self.get_json(key):
            return False
        await self.set_json(key, {"locked": True}, ttl_seconds)
        return True

    async def release_lock(self, key: str) -> None:
        await self.delete(key)


cache_service = CacheService()
