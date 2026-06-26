import pytest
from bot.db.ledger import credit, debit, get_balance
from bot.db.models import User, UserRole, LedgerReason


@pytest.fixture
async def user(db):
    u = User(telegram_id=11111, role=UserRole.client, display_name="Alice")
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def test_get_balance_no_record_returns_zero(db, user):
    assert await get_balance(db, user.id) == 0


async def test_credit_returns_new_balance(db, user):
    balance = await credit(db, user.id, 100, LedgerReason.purchase, ref_id="pay_001")
    assert balance == 100


async def test_credit_twice_accumulates(db, user):
    await credit(db, user.id, 100, LedgerReason.purchase)
    balance = await credit(db, user.id, 50, LedgerReason.purchase)
    assert balance == 150


async def test_debit_sufficient_funds(db, user):
    await credit(db, user.id, 100, LedgerReason.purchase)
    success, balance = await debit(db, user.id, 30, LedgerReason.message, ref_id="sess_1")
    assert success is True
    assert balance == 70


async def test_debit_insufficient_funds(db, user):
    await credit(db, user.id, 10, LedgerReason.purchase)
    success, balance = await debit(db, user.id, 50, LedgerReason.message)
    assert success is False
    assert balance == 10


async def test_debit_zero_balance(db, user):
    success, balance = await debit(db, user.id, 1, LedgerReason.message)
    assert success is False
    assert balance == 0


async def test_ledger_is_immutable_on_failed_debit(db, user):
    from sqlalchemy import select
    from bot.db.models import TokenLedger
    await credit(db, user.id, 5, LedgerReason.purchase)
    await debit(db, user.id, 100, LedgerReason.message)  # fails
    rows = (await db.execute(select(TokenLedger).where(TokenLedger.user_id == user.id))).scalars().all()
    assert len(rows) == 1  # only the credit, no failed debit entry
