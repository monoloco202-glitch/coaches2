from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from .models import TokenBalance, TokenLedger, LedgerReason


async def get_balance(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        select(TokenBalance).where(TokenBalance.user_id == user_id)
    )
    row = result.scalar_one_or_none()
    return row.balance if row else 0


async def credit(
    db: AsyncSession,
    user_id: int,
    amount: int,
    reason: LedgerReason,
    ref_id: str | None = None,
) -> int:
    """Insert ledger entry and update balance. Returns new balance."""
    db.add(TokenLedger(user_id=user_id, delta=amount, reason=reason, ref_id=ref_id))

    result = await db.execute(
        select(TokenBalance).where(TokenBalance.user_id == user_id)
    )
    row = result.scalar_one_or_none()
    if row:
        row.balance += amount
    else:
        row = TokenBalance(user_id=user_id, balance=amount)
        db.add(row)

    await db.commit()
    await db.refresh(row)
    return row.balance


async def debit(
    db: AsyncSession,
    user_id: int,
    amount: int,
    reason: LedgerReason,
    ref_id: str | None = None,
) -> tuple[bool, int]:
    """Deduct tokens if sufficient balance. Returns (success, new_balance)."""
    result = await db.execute(
        select(TokenBalance).where(TokenBalance.user_id == user_id)
    )
    row = result.scalar_one_or_none()
    current = row.balance if row else 0

    if current < amount:
        return False, current

    db.add(TokenLedger(user_id=user_id, delta=-amount, reason=reason, ref_id=ref_id))
    row.balance -= amount
    await db.commit()
    await db.refresh(row)
    return True, row.balance
