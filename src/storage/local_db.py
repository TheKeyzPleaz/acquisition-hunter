"""SQLite fallback storage for local development."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger

from src.models import Business, DealVerdict, ScoreBreakdown, ScoredDeal


class LocalDB:
    """SQLite-based storage for deals. Works without Airtable."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._get_conn()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS deals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    source_url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    asking_price REAL,
                    revenue REAL,
                    cash_flow REAL,
                    ebitda REAL,
                    industry TEXT,
                    location_state TEXT,
                    location_city TEXT,
                    description TEXT NOT NULL,
                    broker_name TEXT,
                    broker_email TEXT,
                    broker_phone TEXT,
                    year_established INTEGER,
                    employees INTEGER,
                    is_franchise BOOLEAN,
                    real_estate_included BOOLEAN,
                    seller_financing BOOLEAN,
                    scraped_at TEXT NOT NULL,
                    raw_data TEXT,

                    -- Score fields
                    total_score INTEGER,
                    verdict TEXT,
                    score_breakdown TEXT,
                    quick_take TEXT,
                    red_flags TEXT,
                    green_flags TEXT,
                    missing_info TEXT,

                    -- Outreach
                    outreach_draft TEXT,

                    -- Pipeline
                    pipeline_stage TEXT DEFAULT 'lead_identified',
                    scored_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    notes TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_deals_source_url ON deals(source_url);
                CREATE INDEX IF NOT EXISTS idx_deals_verdict ON deals(verdict);
                CREATE INDEX IF NOT EXISTS idx_deals_total_score ON deals(total_score);
            """)
            # Migrate: add broker_phone column if missing
            cols = {row[1] for row in conn.execute("PRAGMA table_info(deals)").fetchall()}
            if "broker_phone" not in cols:
                conn.execute("ALTER TABLE deals ADD COLUMN broker_phone TEXT")
            conn.commit()
        finally:
            conn.close()

    def check_exists(self, source_url: str) -> bool:
        """Check if a listing already exists by source URL."""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT 1 FROM deals WHERE source_url = ?", (source_url,)
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def add_business(self, business: Business) -> int:
        """Insert a raw business listing (before scoring)."""
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO deals
                (source, source_url, title, asking_price, revenue, cash_flow,
                 ebitda, industry, location_state, location_city, description,
                 broker_name, broker_email, broker_phone, year_established, employees,
                 is_franchise, real_estate_included, seller_financing,
                 scraped_at, raw_data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    business.source,
                    business.source_url,
                    business.title,
                    business.asking_price,
                    business.revenue,
                    business.cash_flow,
                    business.ebitda,
                    business.industry,
                    business.location_state,
                    business.location_city,
                    business.description,
                    business.broker_name,
                    business.broker_email,
                    business.broker_phone,
                    business.year_established,
                    business.employees,
                    business.is_franchise,
                    business.real_estate_included,
                    business.seller_financing,
                    business.scraped_at.isoformat(),
                    json.dumps(business.raw_data) if business.raw_data else None,
                ),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def add_deal(self, deal: ScoredDeal) -> int:
        """Insert or update a fully scored deal."""
        conn = self._get_conn()
        try:
            score_breakdown = deal.score.model_dump_json()
            red_flags = json.dumps(deal.score.red_flags)
            green_flags = json.dumps(deal.score.green_flags)
            missing_info = json.dumps(deal.score.missing_info)

            cursor = conn.execute(
                """INSERT INTO deals
                (source, source_url, title, asking_price, revenue, cash_flow,
                 ebitda, industry, location_state, location_city, description,
                 broker_name, broker_email, broker_phone, year_established, employees,
                 is_franchise, real_estate_included, seller_financing,
                 scraped_at, raw_data,
                 total_score, verdict, score_breakdown, quick_take,
                 red_flags, green_flags, missing_info,
                 outreach_draft, pipeline_stage, scored_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_url) DO UPDATE SET
                    total_score = excluded.total_score,
                    verdict = excluded.verdict,
                    score_breakdown = excluded.score_breakdown,
                    quick_take = excluded.quick_take,
                    red_flags = excluded.red_flags,
                    green_flags = excluded.green_flags,
                    missing_info = excluded.missing_info,
                    outreach_draft = excluded.outreach_draft,
                    pipeline_stage = excluded.pipeline_stage,
                    scored_at = excluded.scored_at,
                    broker_name = COALESCE(excluded.broker_name, deals.broker_name),
                    broker_email = COALESCE(excluded.broker_email, deals.broker_email),
                    broker_phone = COALESCE(excluded.broker_phone, deals.broker_phone),
                    location_city = COALESCE(excluded.location_city, deals.location_city),
                    location_state = COALESCE(excluded.location_state, deals.location_state),
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    deal.business.source,
                    deal.business.source_url,
                    deal.business.title,
                    deal.business.asking_price,
                    deal.business.revenue,
                    deal.business.cash_flow,
                    deal.business.ebitda,
                    deal.business.industry,
                    deal.business.location_state,
                    deal.business.location_city,
                    deal.business.description,
                    deal.business.broker_name,
                    deal.business.broker_email,
                    deal.business.broker_phone,
                    deal.business.year_established,
                    deal.business.employees,
                    deal.business.is_franchise,
                    deal.business.real_estate_included,
                    deal.business.seller_financing,
                    deal.business.scraped_at.isoformat(),
                    json.dumps(deal.business.raw_data) if deal.business.raw_data else None,
                    deal.score.total_score,
                    deal.score.verdict.value,
                    score_breakdown,
                    deal.score.quick_take,
                    red_flags,
                    green_flags,
                    missing_info,
                    deal.outreach_draft,
                    deal.pipeline_stage,
                    deal.scored_at.isoformat(),
                ),
            )
            conn.commit()
            logger.info(f"Stored deal: {deal.business.title} (score: {deal.score.total_score})")
            return cursor.lastrowid
        finally:
            conn.close()

    def update_stage(self, source_url: str, stage: str) -> None:
        """Move a deal through the pipeline."""
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE deals SET pipeline_stage = ?, updated_at = CURRENT_TIMESTAMP WHERE source_url = ?",
                (stage, source_url),
            )
            conn.commit()
        finally:
            conn.close()

    def get_deals_by_verdict(self, verdict: str) -> list[dict]:
        """Get all deals with a specific verdict."""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM deals WHERE verdict = ? ORDER BY total_score DESC",
                (verdict,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_unscored_listings(self) -> list[dict]:
        """Get listings that haven't been scored yet."""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM deals WHERE total_score IS NULL ORDER BY scraped_at DESC"
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_all_source_urls(self) -> set[str]:
        """Get all source URLs for dedup."""
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT source_url FROM deals").fetchall()
            return {row["source_url"] for row in rows}
        finally:
            conn.close()

    def get_stats(self) -> dict:
        """Get pipeline statistics."""
        conn = self._get_conn()
        try:
            total = conn.execute("SELECT COUNT(*) as c FROM deals").fetchone()["c"]
            scored = conn.execute("SELECT COUNT(*) as c FROM deals WHERE total_score IS NOT NULL").fetchone()["c"]
            by_verdict = {}
            for verdict in DealVerdict:
                count = conn.execute(
                    "SELECT COUNT(*) as c FROM deals WHERE verdict = ?",
                    (verdict.value,),
                ).fetchone()["c"]
                by_verdict[verdict.value] = count
            avg_score = conn.execute(
                "SELECT AVG(total_score) as a FROM deals WHERE total_score IS NOT NULL"
            ).fetchone()["a"]

            return {
                "total_listings": total,
                "scored": scored,
                "unscored": total - scored,
                "by_verdict": by_verdict,
                "average_score": round(avg_score, 1) if avg_score else 0,
            }
        finally:
            conn.close()

    def export_deals(self, verdict: Optional[str] = None) -> list[dict]:
        """Export deals, optionally filtered by verdict."""
        conn = self._get_conn()
        try:
            if verdict:
                rows = conn.execute(
                    "SELECT * FROM deals WHERE verdict = ? ORDER BY total_score DESC",
                    (verdict,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM deals ORDER BY total_score DESC"
                ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
