"""Independent Guardian SQLAlchemy session & Base."""

from __future__ import annotations

import os
import ssl
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from guardian_app.config import guardian_settings

parsed = urlparse(guardian_settings.GUARDIAN_DATABASE_URL)
raw_query_params = dict(parse_qsl(parsed.query))
query_params = [(k, v) for k, v in parse_qsl(parsed.query) if k not in ("ssl", "sslmode")]
db_url = urlunparse(parsed._replace(query=urlencode(query_params)))

connect_args = {}
if db_url.startswith("postgresql"):
    is_prod = os.getenv("VERCEL") == "1" or guardian_settings.ENVIRONMENT.lower() == "production"
    db_host = (parsed.hostname or "").lower()
    is_local_db_host = db_host in ("localhost", "127.0.0.1", "::1", "guardian_postgres", "postgres", "db", "")
    ssl_mode = raw_query_params.get("sslmode", "").lower()

    connect_args = {
        "prepared_statement_cache_size": 0,
        "statement_cache_size": 0,
    }
    if is_prod or not is_local_db_host:
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = True
        ssl_context.verify_mode = ssl.CERT_REQUIRED
        connect_args["ssl"] = ssl_context
    elif ssl_mode in ("require", "verify-ca", "verify-full"):
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        connect_args["ssl"] = ssl_context
    else:
        connect_args["ssl"] = False

engine = create_async_engine(
    db_url,
    echo=False,
    future=True,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_size=10,
    max_overflow=10,
    pool_timeout=20,
    connect_args=connect_args,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

Base = declarative_base()


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
