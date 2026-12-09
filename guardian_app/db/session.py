"""Independent Guardian SQLAlchemy session & Base."""

from __future__ import annotations

import os
import ssl
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from guardian_app.config import guardian_settings

parsed = urlparse(guardian_settings.GUARDIAN_DATABASE_URL)
query_params = [(k, v) for k, v in parse_qsl(parsed.query) if k not in ("ssl", "sslmode")]
db_url = urlunparse(parsed._replace(query=urlencode(query_params)))

connect_args = {}
if db_url.startswith("postgresql"):
    ssl_context = ssl.create_default_context()
    is_prod = os.getenv("VERCEL") == "1" or guardian_settings.ENVIRONMENT.lower() == "production"
    if is_prod:
        ssl_context.check_hostname = True
        ssl_context.verify_mode = ssl.CERT_REQUIRED
    else:
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
    connect_args = {
        "ssl": ssl_context,
        "prepared_statement_cache_size": 0,
        "statement_cache_size": 0,
    }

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
