"""Shared schema building blocks."""

from __future__ import annotations

from decimal import InvalidOperation
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, PlainValidator

from app.utils.money import Decimal, is_valid_amount, isfinite


def _validate_money(value: Any) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        # InvalidOperation is not a ValueError, so without this pydantic would
        # not report a 422 and "abc" became a 500.
        raise ValueError("amount must be a decimal number") from exc
    if not is_valid_amount(d):
        raise ValueError("amount must be a non-negative decimal")
    return d


def _validate_signed(value: Any) -> Decimal:
    d = Decimal(str(value))
    if not isfinite(float(d)):
        raise ValueError("amount must be a finite decimal")
    if abs(d) >= Decimal("1e15"):
        raise ValueError("amount out of range")
    return d


def _plain(v: Decimal) -> str:
    """Fixed-point string: ``str(Decimal('1E+1'))`` would leak scientific notation."""
    return format(v, "f")


# Money serialized as a string in JSON so decimal precision is never lost
# (binary float conversion would break financial accuracy, PRD NFR).
Money = Annotated[
    Decimal,
    PlainValidator(_validate_money),
    PlainSerializer(_plain, return_type=str),
]

# Signed money: variances and deltas may be negative (PRD # 24).
SignedMoney = Annotated[
    Decimal,
    PlainValidator(_validate_signed),
    PlainSerializer(_plain, return_type=str),
]


# Every money column in Postgres is NUMERIC(20, 10): at most 10 digits before
# the decimal point. Request fields that get stored use MoneyIn, so a too-large
# value is a 422 here instead of a "numeric field overflow" 500 from the DB.
MAX_STORABLE_AMOUNT = Decimal("1e10")


def _validate_money_in(value: Any) -> Decimal:
    d = _validate_money(value)
    if d >= MAX_STORABLE_AMOUNT:
        raise ValueError("amount must be less than 10000000000")
    return d


MoneyIn = Annotated[Decimal, PlainValidator(_validate_money_in)]


def decimals_field(**kwargs: Any) -> Any:
    return Field(default=Decimal("0"), **kwargs)


class APIModel(BaseModel):
    """Base response model enabling ORM attribute mapping."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str | None = None


class GenericError(BaseModel):
    error: ErrorDetail
