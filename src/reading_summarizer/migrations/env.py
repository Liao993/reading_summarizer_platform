from alembic import context
from sqlalchemy import create_engine, make_url, pool

url = make_url(context.config.attributes["database_url"])
engine = create_engine(
    url.set(drivername="postgresql+psycopg"), poolclass=pool.NullPool
)

with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
