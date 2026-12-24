"""Budget admin routes (PRD # 28)."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import require_admin
from app.api.dependencies import budget_repo_dep
from app.core.audit import audit, key_actor
from app.core.exceptions import InvalidRequestError
from app.db.models import Budget
from app.repositories.budget_repository import BudgetRepository
from app.schemas.budget import BudgetCreate, BudgetOut, BudgetUpdate

router = APIRouter(prefix="/budgets", tags=["budget"])


async def _get_or_404(repo: BudgetRepository, budget_id: int) -> Budget:
    budget = await repo.get(budget_id)
    if budget is None:
        raise HTTPException(status_code=404, detail="budget not found")
    return budget


@router.post("", response_model=BudgetOut, status_code=201)
async def create_budget(
    body: BudgetCreate,
    repo: BudgetRepository = Depends(budget_repo_dep),
    key: str = Depends(require_admin),
) -> BudgetOut:
    row = await repo.create(
        scope_type=body.scope_type,
        scope_id=body.scope_id,
        period_type=body.period_type,
        limit_amount=body.limit_amount,
        currency=body.currency,
        warning_threshold=body.warning_threshold,
        critical_threshold=body.critical_threshold,
        enforcement_mode=body.enforcement_mode,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
    )
    audit(
        "audit_budget_created",
        actor=key_actor(key),
        budget_id=row.id,
        scope_type=row.scope_type,
        scope_id=row.scope_id,
        period_type=row.period_type,
    )
    return BudgetOut.model_validate(row)


@router.get("/{budget_id}", response_model=BudgetOut)
async def get_budget(
    budget_id: int, repo: BudgetRepository = Depends(budget_repo_dep)
) -> BudgetOut:
    return BudgetOut.model_validate(await _get_or_404(repo, budget_id))


def _check_thresholds_as_stored(body: BudgetUpdate, budget: Budget) -> None:
    """Validate the threshold pair as it will be stored after the PATCH.

    decide() requires 0 < warning <= critical <= 1. Patching only one threshold
    used to skip the check, so {"warning_threshold": "0.95"} against a stored
    critical of 0.90 was saved and every later estimate/generate for the scope
    failed with a 500.
    """
    warning = budget.warning_threshold if body.warning_threshold is None else body.warning_threshold
    critical = (
        budget.critical_threshold if body.critical_threshold is None else body.critical_threshold
    )
    if not (Decimal("0") < warning <= critical <= Decimal("1")):
        raise InvalidRequestError(
            "thresholds must satisfy 0 < warning_threshold <= critical_threshold <= 1"
        )


@router.patch("/{budget_id}", response_model=BudgetOut)
async def update_budget(
    budget_id: int,
    body: BudgetUpdate,
    repo: BudgetRepository = Depends(budget_repo_dep),
    key: str = Depends(require_admin),
) -> BudgetOut:
    budget = await _get_or_404(repo, budget_id)
    _check_thresholds_as_stored(body, budget)
    if body.warning_threshold is not None and body.critical_threshold is not None:
        if body.warning_threshold > body.critical_threshold:
            raise InvalidRequestError("warning_threshold must be <= critical_threshold")
    # ends_at is the one field where null is meaningful ("no end date"), so
    # only touch it when the client actually sent it. Omitting it used to
    # clear it.
    ends_at_change = {"ends_at": body.ends_at} if "ends_at" in body.model_fields_set else {}
    row = await repo.update(
        budget,
        limit_amount=body.limit_amount,
        warning_threshold=body.warning_threshold,
        critical_threshold=body.critical_threshold,
        enforcement_mode=body.enforcement_mode,
        **ends_at_change,
    )
    audit(
        "audit_budget_updated",
        actor=key_actor(key),
        budget_id=row.id,
        scope_type=row.scope_type,
        scope_id=row.scope_id,
    )
    return BudgetOut.model_validate(row)
