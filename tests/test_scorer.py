"""Tests for scoring models and logic."""

from src.models import Business, DealVerdict, ScoreBreakdown


class TestScoreBreakdown:
    def test_verdict_thresholds(self):
        """Verify verdict assignment logic."""
        assert DealVerdict.PRIORITY == "priority"
        assert DealVerdict.REVIEW == "review"
        assert DealVerdict.WATCHLIST == "watchlist"
        assert DealVerdict.PASS == "pass"

    def test_score_breakdown_validation(self):
        """Test that score fields enforce bounds."""
        score = ScoreBreakdown(
            ebitda_score=25,
            ebitda_notes="Strong cash flow",
            price_score=20,
            price_notes="Good multiple",
            owner_dependency_score=15,
            owner_dependency_notes="Semi-absentee",
            industry_stability_score=15,
            industry_stability_notes="Essential services",
            geographic_fit_score=10,
            geographic_fit_notes="Target state",
            competitive_moat_score=10,
            competitive_moat_notes="Strong brand",
            deal_structure_score=5,
            deal_structure_notes="Seller financing confirmed",
            total_score=100,
            verdict=DealVerdict.PRIORITY,
            quick_take="Perfect deal.",
            red_flags=[],
            green_flags=["Everything looks great"],
            missing_info=[],
            suggested_next_step="Call broker immediately",
        )
        assert score.total_score == 100
        assert score.verdict == DealVerdict.PRIORITY

    def test_score_breakdown_max_values(self):
        """Verify max field values are enforced by pydantic."""
        import pytest
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            ScoreBreakdown(
                ebitda_score=30,  # Max is 25
                ebitda_notes="Over max",
                price_score=0,
                price_notes="",
                owner_dependency_score=0,
                owner_dependency_notes="",
                industry_stability_score=0,
                industry_stability_notes="",
                geographic_fit_score=0,
                geographic_fit_notes="",
                competitive_moat_score=0,
                competitive_moat_notes="",
                deal_structure_score=0,
                deal_structure_notes="",
                total_score=30,
                verdict=DealVerdict.PASS,
                quick_take="",
                red_flags=[],
                green_flags=[],
                missing_info=[],
                suggested_next_step="",
            )


class TestBusiness:
    def test_business_creation(self):
        biz = Business(
            source="bizbuysell",
            source_url="https://example.com/listing/1",
            title="Test Business",
            description="A test business listing.",
        )
        assert biz.source == "bizbuysell"
        assert biz.asking_price is None
        assert biz.scraped_at is not None
