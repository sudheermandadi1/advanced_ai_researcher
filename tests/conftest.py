import os

from dotenv import load_dotenv

load_dotenv()

import uuid
import pytest


@pytest.fixture
def session_id():
    return f"test-{uuid.uuid4().hex}"

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

if not TEST_DATABASE_URL:
    raise RuntimeError("TEST_DATABASE_URL is missing")

if "test_reseracher" not in TEST_DATABASE_URL:
    raise RuntimeError("Tests must use the research_test database")

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["OPENAI_API_KEY"] = "test-key-not-used"
os.environ["AWS_REGION"] = "eu-central-1"
os.environ["SQS_QUEUE_URL"] = ""
os.environ["CORS_ORIGINS"] = "http://testserver"

import pytest_asyncio


@pytest_asyncio.fixture(scope="function", autouse=True)
async def prepare_test_database():
    from backend.database import Base, engine

    if not Base.metadata.tables:
        raise RuntimeError(
            "No SQLAlchemy models registered in Base.metadata"
        )

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    yield

    await engine.dispose()