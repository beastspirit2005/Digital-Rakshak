import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from domain.models.user import User
from core.config import settings

async def seed_admin():
    db_url = settings.DATABASE_URL
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        admin_email = os.environ.get("ADMIN_EMAIL", "admin@example.com").strip().lower()
        from sqlalchemy import text
        result = await session.execute(text("SELECT id FROM users WHERE email = :email"), {"email": admin_email})
        row = result.fetchone()

        if not row:
            new_user = User(
                email=admin_email,
                full_name="Platform Admin",
                role="admin",
                is_active=True,
                is_approved=True,
            )
            session.add(new_user)
            await session.commit()
            print("Admin user seeded successfully.")
        else:
            print("Admin user already exists.")
            
if __name__ == "__main__":
    asyncio.run(seed_admin())
