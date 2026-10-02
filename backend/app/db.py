from sqlalchemy import create_engine

from app.config import settings

# pool_pre_ping avoids errors on stale connections after the DB restarts
engine = create_engine(settings.database_url, pool_pre_ping=True)
