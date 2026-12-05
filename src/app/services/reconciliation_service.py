"""Estimate-vs-actual reconciliation (PRD # 24, Phase 6).

Pure logic: given estimated and actual costs, compute the variance and the
percentage variance. Percentage is None when the estimate is zero (undefined).
"""

from __future__ import annotations

from decimal import Decimal

from app.domain.usage import ReconciliationResult

HUNDRED = Decimal("100")

# usage_records.variance_percent is NUMERIC(20, 10): at most 10 digits before the
# point. A tiny estimate against a normal actual (0.00000001 vs 10) is a ~1e11 %
# variance, which overflowed the column and failed the whole usage write with a
# 500. Cap it instead: anything this large is "wildly off" either way, and the
# capped value still trips the variance anomaly alert. Actual cost is never
# negative, so the percent never goes below -100 and needs no lower cap.
MAX_VARIANCE_PERCENT = Decimal("9999999999")


class ReconciliationService:
    @staticmethod
    def reconcile(estimated_cost: Decimal, actual_cost: Decimal) -> ReconciliationResult:
        variance = actual_cost - estimated_cost
        if estimated_cost == 0:
            variance_percent = None
        else:
            variance_percent = min((variance / estimated_cost) * HUNDRED, MAX_VARIANCE_PERCENT)
        return ReconciliationResult(
            estimated_cost=estimated_cost,
            actual_cost=actual_cost,
            variance_amount=variance,
            variance_percent=variance_percent,
        )
