from pathlib import Path

from sqlalchemy import JSON, Column, Integer, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from blackbox.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String, primary_key=True)
    value = Column(JSON, nullable=False)


class DemoReceipt(Base):
    __tablename__ = "demo_receipts"

    id = Column(Integer, primary_key=True)
    data = Column(JSON, nullable=False)


class ExperimentRecord(Base):
    __tablename__ = "experiments"

    id = Column(String, primary_key=True)
    started_at = Column(String, index=True, nullable=False)
    status = Column(String, index=True, nullable=False)
    data = Column(JSON, nullable=False)


def database(url: str = DATABASE_URL):
    if url.startswith("sqlite:///") and url != "sqlite:///:memory:":
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _):
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(engine)
    return engine, sessionmaker(engine)
