import os
from psycopg_pool import AsyncConnectionPool
from pgvector.psycopg import register_vector_async
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/edgeline2027")


async def configure_connection(conn):
    await register_vector_async(conn)


pool = AsyncConnectionPool(
    conninfo=DATABASE_URL,
    kwargs={"autocommit": True, "prepare_threshold": 0},
    min_size=4,
    max_size=25,
    open=False,
    configure=configure_connection,
)
