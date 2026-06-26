import pytest
from unittest.mock import AsyncMock
from bot.proxy import relay_message
from bot.db.models import (
    User, UserRole, Coach, CoachStatus,
    Session, SessionStatus
)
from bot.db.ledger import credit
from bot.db.models import LedgerReason


@pytest.fixture
async def client_user(db):
    u = User(telegram_id=111, role=UserRole.client, display_name="Alice")
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
async def coach_user(db):
    u = User(telegram_id=222, role=UserRole.coach, display_name="Bob Coach")
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
async def coach(db, coach_user):
    c = Coach(
        user_id=coach_user.id, name="Bob", bio="Expert",
        tokens_per_message=5, status=CoachStatus.approved
    )
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


@pytest.fixture
async def funded_session(db, client_user, coach_user, coach):
    await credit(db, client_user.id, 100, LedgerReason.purchase)
    s = Session(client_id=client_user.id, coach_id=coach_user.id, status=SessionStatus.active)
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return s


async def test_client_message_relayed_to_coach(db, client_user, coach_user, coach, funded_session):
    bot = AsyncMock()
    result = await relay_message(bot, db, sender_telegram_id=111, msg_id=1001, text="hola")
    assert result["success"] is True
    bot.send_message.assert_called_once_with(
        chat_id=222, text="[Alice]: hola"
    )


async def test_coach_message_relayed_to_client(db, client_user, coach_user, coach, funded_session):
    bot = AsyncMock()
    result = await relay_message(bot, db, sender_telegram_id=222, msg_id=2001, text="hola cliente")
    assert result["success"] is True
    bot.send_message.assert_called_once_with(
        chat_id=111, text="[Bob]: hola cliente"
    )


async def test_tokens_deducted_per_message(db, client_user, coach_user, coach, funded_session):
    from bot.db.ledger import get_balance
    bot = AsyncMock()
    await relay_message(bot, db, sender_telegram_id=111, msg_id=1002, text="msg")
    assert await get_balance(db, client_user.id) == 95  # 100 - 5


async def test_deduplication_blocks_retry(db, client_user, coach_user, coach, funded_session):
    bot = AsyncMock()
    await relay_message(bot, db, sender_telegram_id=111, msg_id=1003, text="original")
    result = await relay_message(bot, db, sender_telegram_id=111, msg_id=1003, text="original")
    assert result["success"] is False
    assert result["reason"] == "duplicate"
    assert bot.send_message.call_count == 1


async def test_insufficient_tokens_blocks_message(db, client_user, coach_user, coach):
    # No credit — zero balance
    s = Session(client_id=client_user.id, coach_id=coach_user.id, status=SessionStatus.active)
    db.add(s)
    await db.commit()
    bot = AsyncMock()
    result = await relay_message(bot, db, sender_telegram_id=111, msg_id=1004, text="msg")
    assert result["success"] is False
    assert result["reason"] == "insufficient_tokens"
    bot.send_message.assert_not_called()


async def test_no_active_session_blocks_message(db, client_user):
    bot = AsyncMock()
    result = await relay_message(bot, db, sender_telegram_id=111, msg_id=1005, text="msg")
    assert result["success"] is False
    assert result["reason"] == "no_active_session"
