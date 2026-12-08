"""One bounded async MongoDB client per application lifespan."""

from typing import Any

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings

Document = dict[str, Any]
Database = AsyncDatabase[Document]


def create_client(settings: Settings) -> AsyncMongoClient[Document]:
    return AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(),
        appname="neuroroute",
        tz_aware=True,
        connect=False,
        maxPoolSize=settings.mongodb_max_pool_size,
        serverSelectionTimeoutMS=settings.mongodb_server_selection_timeout_ms,
        connectTimeoutMS=settings.mongodb_connect_timeout_ms,
        socketTimeoutMS=settings.mongodb_connect_timeout_ms,
        timeoutMS=settings.mongodb_operation_timeout_ms,
    )
