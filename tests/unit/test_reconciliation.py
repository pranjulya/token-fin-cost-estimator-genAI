"""Unit tests for estimate-vs-actual reconciliation."""

from __future__ import annotations

from decimal import Decimal

from app.services.reconciliation_service import ReconciliationService


class TestReconciliation:
    def test_actual_less_than_estimate(self):
        r = ReconciliationService.reconcile(Decimal("0.031"), Decimal("0.026"))
        assert r.variance_amount == Decimal("-0.005")
        assert r.variance_percent == Decimal("-16.12903225806451612903225806")

    def test_exact_match(self):
        r = ReconciliationService.reconcile(Decimal("1"), Decimal("1"))
        assert r.variance_amount == Decimal("0")
        assert r.variance_percent == Decimal("0")

    def test_zero_estimate_percent_none(self):
        r = ReconciliationService.reconcile(Decimal("0"), Decimal("0.5"))
        assert r.variance_amount == Decimal("0.5")
        assert r.variance_percent is None

    def test_actual_greater(self):
        r = ReconciliationService.reconcile(Decimal("10"), Decimal("15"))
        assert r.variance_percent == Decimal("50")

    def test_huge_percent_is_capped_to_fit_the_column(self):
        """Regression: variance_percent is stored in NUMERIC(20, 10) (max 10 integer
        digits). A tiny estimate against a normal actual (0.00000001 vs 10) is a
        ~100,000,000,000% variance and used to overflow the column -> 500."""
        from app.services.reconciliation_service import MAX_VARIANCE_PERCENT

        r = ReconciliationService.reconcile(Decimal("0.00000001"), Decimal("10"))
        assert r.variance_amount == Decimal("9.99999999")
        assert r.variance_percent == MAX_VARIANCE_PERCENT
        assert r.variance_percent < Decimal("1e10")

    def test_negative_percent_never_reaches_the_cap(self):
        # actual >= 0, so the percent can never go below -100.
        r = ReconciliationService.reconcile(Decimal("5"), Decimal("0"))
        assert r.variance_percent == Decimal("-100")
