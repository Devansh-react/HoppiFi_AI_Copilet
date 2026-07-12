import json
import logging
import socket
from urllib.parse import urlparse
from enum import StrEnum
from typing import Any

import aio_pika

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class JobQueue(StrEnum):
    notifications = "notifications"
    email = "email"
    audit = "audit"
    analytics = "analytics"


class JobPublisher:
    allowed_queues = {queue.value for queue in JobQueue}

    async def publish(self, queue: JobQueue, payload: dict[str, Any]) -> None:
        if queue.value not in self.allowed_queues:
            raise ValueError("RabbitMQ is restricted to notification, email, audit, and analytics jobs")
        try:
            parsed = urlparse(get_settings().rabbitmq_url)
            host = parsed.hostname or "localhost"
            port = parsed.port or 5672
            with socket.create_connection((host, port), timeout=0.5):
                pass
            connection = await aio_pika.connect_robust(get_settings().rabbitmq_url, timeout=2)
            async with connection:
                channel = await connection.channel()
                await channel.default_exchange.publish(
                    aio_pika.Message(body=json.dumps(payload, default=str).encode("utf-8")),
                    routing_key=queue.value,
                )
        except Exception:
            logger.info("RabbitMQ unavailable; recorded %s job locally", queue.value, extra={"payload": payload})


job_publisher = JobPublisher()
