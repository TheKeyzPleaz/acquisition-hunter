"""Tests for pipeline components."""

import json
import tempfile
from pathlib import Path

from src.models import Business, DealVerdict, ScoreBreakdown, ScoredDeal
from src.storage.local_db import LocalDB
from src.utils.dedup import Deduplicator


class TestLocalDB:
    def _get_db(self) -> LocalDB:
        tmp = tempfile.mkdtemp()
        return LocalDB(Path(tmp) / "test.db")

    def test_add_and_check_exists(self):
        db = self._get_db()
        biz = Business(
            source="test",
            source_url="https://example.com/1",
            title="Test Biz",
            description="A test.",
        )
        db.add_business(biz)
        assert db.check_exists("https://example.com/1")
        assert not db.check_exists("https://example.com/2")

    def test_get_all_source_urls(self):
        db = self._get_db()
        for i in range(3):
            biz = Business(
                source="test",
                source_url=f"https://example.com/{i}",
                title=f"Biz {i}",
                description="Test",
            )
            db.add_business(biz)

        urls = db.get_all_source_urls()
        assert len(urls) == 3
        assert "https://example.com/0" in urls

    def test_add_scored_deal(self):
        db = self._get_db()
        biz = Business(
            source="test",
            source_url="https://example.com/scored",
            title="Scored Biz",
            description="A scored business.",
        )
        score = ScoreBreakdown(
            ebitda_score=20,
            ebitda_notes="Good",
            price_score=15,
            price_notes="Reasonable",
            owner_dependency_score=10,
            owner_dependency_notes="Has staff",
            industry_stability_score=10,
            industry_stability_notes="Stable",
            geographic_fit_score=10,
            geographic_fit_notes="Target state",
            competitive_moat_score=7,
            competitive_moat_notes="Moderate",
            deal_structure_score=3,
            deal_structure_notes="Likely",
            total_score=75,
            verdict=DealVerdict.PRIORITY,
            quick_take="Good deal.",
            red_flags=["None"],
            green_flags=["Strong cash flow"],
            missing_info=["Employee count"],
            suggested_next_step="Call broker",
        )
        deal = ScoredDeal(business=biz, score=score)
        db.add_deal(deal)

        deals = db.get_deals_by_verdict("priority")
        assert len(deals) == 1
        assert deals[0]["total_score"] == 75

    def test_stats(self):
        db = self._get_db()
        biz = Business(
            source="test",
            source_url="https://example.com/stats",
            title="Stats Biz",
            description="For stats test.",
        )
        db.add_business(biz)
        stats = db.get_stats()
        assert stats["total_listings"] == 1
        assert stats["unscored"] == 1


class TestDeduplicator:
    def test_filter_new(self):
        known = {"https://example.com/1", "https://example.com/2"}
        dedup = Deduplicator(known)

        listings = [
            Business(source="test", source_url="https://example.com/1", title="Old", description="x"),
            Business(source="test", source_url="https://example.com/3", title="New", description="x"),
            Business(source="test", source_url="https://example.com/3", title="Dupe", description="x"),
        ]

        new = dedup.filter_new(listings)
        assert len(new) == 1
        assert new[0].title == "New"
