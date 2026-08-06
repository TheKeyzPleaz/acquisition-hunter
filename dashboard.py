"""Streamlit dashboard for Acquisition Hunter."""

import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

# --- Config ---
DB_PATH = Path(__file__).parent / "data" / "acquisition_hunter.db"

st.set_page_config(
    page_title="Acquisition Hunter",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource
def get_db():
    """Get SQLite connection."""
    return sqlite3.connect(str(DB_PATH), check_same_thread=False)


def load_deals(verdict_filter=None, state_filter=None, min_score=0, source_filter=None):
    """Load deals from SQLite."""
    conn = get_db()
    query = """
        SELECT
            title, source, source_url, location_state, location_city,
            industry, asking_price, revenue, cash_flow, ebitda,
            total_score, verdict, quick_take, red_flags, green_flags,
            missing_info, suggested_next_step, outreach_draft,
            pipeline_stage, broker_name, broker_email, broker_phone,
            year_established, employees, scraped_at
        FROM deals
        WHERE 1=1
    """
    params = []

    if verdict_filter and verdict_filter != "All":
        query += " AND verdict = ?"
        params.append(verdict_filter.lower())

    if state_filter and state_filter != "All":
        query += " AND location_state = ?"
        params.append(state_filter)

    if min_score > 0:
        query += " AND total_score >= ?"
        params.append(min_score)

    if source_filter and source_filter != "All":
        query += " AND source = ?"
        params.append(source_filter)

    query += " ORDER BY total_score DESC"

    try:
        df = pd.read_sql_query(query, conn, params=params)
        return df
    except Exception:
        return pd.DataFrame()


def load_stats():
    """Load pipeline statistics."""
    conn = get_db()
    try:
        stats = {}
        stats["total"] = pd.read_sql_query("SELECT COUNT(*) as n FROM deals", conn).iloc[0]["n"]
        stats["scored"] = pd.read_sql_query(
            "SELECT COUNT(*) as n FROM deals WHERE total_score IS NOT NULL", conn
        ).iloc[0]["n"]
        stats["unscored"] = pd.read_sql_query(
            "SELECT COUNT(*) as n FROM deals WHERE total_score IS NULL", conn
        ).iloc[0]["n"]
        stats["priority"] = pd.read_sql_query(
            "SELECT COUNT(*) as n FROM deals WHERE verdict = 'priority'", conn
        ).iloc[0]["n"]
        stats["review"] = pd.read_sql_query(
            "SELECT COUNT(*) as n FROM deals WHERE verdict = 'review'", conn
        ).iloc[0]["n"]
        stats["avg_score"] = pd.read_sql_query(
            "SELECT ROUND(AVG(total_score), 1) as n FROM deals WHERE total_score IS NOT NULL", conn
        ).iloc[0]["n"] or 0

        # By source
        stats["by_source"] = pd.read_sql_query(
            "SELECT source, COUNT(*) as count FROM deals GROUP BY source ORDER BY count DESC", conn
        )

        # By state
        stats["by_state"] = pd.read_sql_query(
            """SELECT location_state as state, COUNT(*) as count
               FROM deals WHERE location_state IS NOT NULL
               GROUP BY location_state ORDER BY count DESC LIMIT 15""", conn
        )

        # By verdict
        stats["by_verdict"] = pd.read_sql_query(
            """SELECT verdict, COUNT(*) as count
               FROM deals WHERE verdict IS NOT NULL
               GROUP BY verdict ORDER BY count DESC""", conn
        )

        return stats
    except Exception:
        return None


def format_currency(val):
    """Format a number as currency."""
    if pd.isna(val) or val is None:
        return "—"
    return f"${val:,.0f}"


# ==================== SIDEBAR ====================
st.sidebar.title("Acquisition Hunter")
page = st.sidebar.radio("Navigate", ["Dashboard", "Deal Browser", "Pipeline", "Run Pipeline"])

# ==================== DASHBOARD ====================
if page == "Dashboard":
    st.title("Deal Pipeline Dashboard")

    stats = load_stats()
    if stats is None:
        st.warning("No database found. Run the pipeline first: `python -m src.main run`")
        st.stop()

    # KPI Cards
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Total Deals", stats["total"])
    col2.metric("Scored", stats["scored"])
    col3.metric("Priority", stats["priority"], delta=None)
    col4.metric("Review", stats["review"])
    col5.metric("Avg Score", stats["avg_score"])

    st.divider()

    # Charts
    c1, c2 = st.columns(2)

    with c1:
        st.subheader("Deals by Source")
        if not stats["by_source"].empty:
            st.bar_chart(stats["by_source"].set_index("source"))

    with c2:
        st.subheader("Deals by State")
        if not stats["by_state"].empty:
            st.bar_chart(stats["by_state"].set_index("state"))

    st.subheader("Deals by Verdict")
    if not stats["by_verdict"].empty:
        st.bar_chart(stats["by_verdict"].set_index("verdict"))


# ==================== DEAL BROWSER ====================
elif page == "Deal Browser":
    st.title("Browse Deals")

    # Filters
    conn = get_db()
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        verdict_options = ["All", "Priority", "Review", "Watchlist", "Pass"]
        verdict_filter = st.selectbox("Verdict", verdict_options, index=0)

    with col2:
        try:
            states = pd.read_sql_query(
                "SELECT DISTINCT location_state FROM deals WHERE location_state IS NOT NULL ORDER BY location_state",
                conn,
            )["location_state"].tolist()
        except Exception:
            states = []
        state_filter = st.selectbox("State", ["All"] + states, index=0)

    with col3:
        try:
            sources = pd.read_sql_query(
                "SELECT DISTINCT source FROM deals ORDER BY source", conn
            )["source"].tolist()
        except Exception:
            sources = []
        source_filter = st.selectbox("Source", ["All"] + sources, index=0)

    with col4:
        min_score = st.slider("Min Score", 0, 100, 0)

    df = load_deals(
        verdict_filter=verdict_filter,
        state_filter=state_filter,
        min_score=min_score,
        source_filter=source_filter,
    )

    if df.empty:
        st.info("No deals match your filters.")
    else:
        st.write(f"**{len(df)} deals found**")

        # Summary table
        display_cols = [
            "title", "source", "location_state", "industry",
            "asking_price", "cash_flow", "total_score", "verdict",
        ]
        display_df = df[display_cols].copy()
        display_df["asking_price"] = display_df["asking_price"].apply(format_currency)
        display_df["cash_flow"] = display_df["cash_flow"].apply(format_currency)
        display_df.columns = [
            "Business", "Source", "State", "Industry",
            "Asking Price", "Cash Flow", "Score", "Verdict",
        ]

        # Clickable table
        selection = st.dataframe(
            display_df,
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
        )

        # Detail view
        selected_rows = selection.selection.rows if selection.selection else []
        if selected_rows:
            idx = selected_rows[0]
            deal = df.iloc[idx]

            st.divider()
            st.subheader(deal["title"])

            # Info columns
            c1, c2, c3 = st.columns(3)
            with c1:
                st.write(f"**Source:** {deal['source']}")
                st.write(f"**State:** {deal['location_state'] or '—'}")
                st.write(f"**City:** {deal['location_city'] or '—'}")
                st.write(f"**Industry:** {deal['industry'] or '—'}")
                if deal.get("year_established"):
                    st.write(f"**Established:** {int(deal['year_established'])}")
                if deal.get("employees"):
                    st.write(f"**Employees:** {int(deal['employees'])}")

            with c2:
                st.write(f"**Asking Price:** {format_currency(deal['asking_price'])}")
                st.write(f"**Revenue:** {format_currency(deal['revenue'])}")
                st.write(f"**Cash Flow:** {format_currency(deal['cash_flow'])}")
                st.write(f"**EBITDA:** {format_currency(deal['ebitda'])}")

            with c3:
                score = deal.get("total_score")
                if score:
                    st.metric("Score", f"{int(score)}/100")
                verdict = deal.get("verdict", "")
                if verdict:
                    color = {
                        "priority": "green", "review": "orange",
                        "watchlist": "blue", "pass": "red",
                    }.get(verdict, "gray")
                    st.markdown(f"**Verdict:** :{color}[{verdict.upper()}]")

            # Quick Take
            if deal.get("quick_take"):
                st.info(deal["quick_take"])

            # Flags
            fc1, fc2, fc3 = st.columns(3)
            with fc1:
                if deal.get("green_flags"):
                    st.markdown("**Green Flags**")
                    st.success(deal["green_flags"])
            with fc2:
                if deal.get("red_flags"):
                    st.markdown("**Red Flags**")
                    st.error(deal["red_flags"])
            with fc3:
                if deal.get("missing_info"):
                    st.markdown("**Missing Info**")
                    st.warning(deal["missing_info"])

            # Broker info
            if deal.get("broker_name") or deal.get("broker_email"):
                st.markdown("**Broker Contact**")
                broker_parts = []
                if deal.get("broker_name"):
                    broker_parts.append(deal["broker_name"])
                if deal.get("broker_email"):
                    broker_parts.append(deal["broker_email"])
                if deal.get("broker_phone"):
                    broker_parts.append(deal["broker_phone"])
                st.write(" | ".join(broker_parts))

            # Outreach draft
            if deal.get("outreach_draft"):
                with st.expander("Outreach Draft Email"):
                    st.text(deal["outreach_draft"])

            # Link to listing
            if deal.get("source_url"):
                st.link_button("View Original Listing", deal["source_url"])

        # Export
        st.divider()
        csv = df.to_csv(index=False)
        st.download_button(
            "Download CSV",
            csv,
            file_name="acquisition_hunter_deals.csv",
            mime="text/csv",
        )


# ==================== PIPELINE ====================
elif page == "Pipeline":
    st.title("Pipeline Stages")

    conn = get_db()
    try:
        stages_df = pd.read_sql_query(
            """SELECT pipeline_stage, COUNT(*) as count
               FROM deals WHERE pipeline_stage IS NOT NULL
               GROUP BY pipeline_stage ORDER BY count DESC""",
            conn,
        )
        if not stages_df.empty:
            st.bar_chart(stages_df.set_index("pipeline_stage"))

        # Priority deals needing action
        st.subheader("Priority Deals — Ready for Outreach")
        priority_df = load_deals(verdict_filter="Priority")
        if not priority_df.empty:
            for _, deal in priority_df.iterrows():
                with st.expander(f"[{int(deal['total_score'])}] {deal['title']} — {deal['location_state'] or 'Online'}"):
                    st.write(deal.get("quick_take", ""))
                    if deal.get("outreach_draft"):
                        st.text(deal["outreach_draft"])
                    if deal.get("source_url"):
                        st.link_button("View Listing", deal["source_url"])
        else:
            st.info("No priority deals yet. Run the pipeline to score listings.")

    except Exception as e:
        st.error(f"Error loading pipeline data: {e}")


# ==================== RUN PIPELINE ====================
elif page == "Run Pipeline":
    st.title("Run Pipeline")
    st.write("Trigger pipeline operations from the dashboard.")

    st.warning("Pipeline runs can take several minutes depending on the number of scrapers and listings.")

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Scrape Only")
        st.write("Run all scrapers to collect new listings (no scoring).")
        max_pages = st.number_input("Max pages per scraper", min_value=1, max_value=20, value=3)
        if st.button("Run Scrapers"):
            with st.spinner("Running scrapers..."):
                import subprocess
                result = subprocess.run(
                    ["python", "-m", "src.main", "scrape", "--max-pages", str(max_pages)],
                    capture_output=True, text=True, cwd=str(Path(__file__).parent),
                )
                if result.returncode == 0:
                    st.success(result.stdout)
                else:
                    st.error(result.stderr or result.stdout)

    with col2:
        st.subheader("Score Unscored")
        st.write("Score all listings in the database that haven't been scored yet.")
        if st.button("Score Unscored"):
            with st.spinner("Scoring unscored listings..."):
                import subprocess
                result = subprocess.run(
                    ["python", "-m", "src.main", "score-unscored"],
                    capture_output=True, text=True, cwd=str(Path(__file__).parent),
                )
                if result.returncode == 0:
                    st.success(result.stdout)
                else:
                    st.error(result.stderr or result.stdout)

    st.divider()
    st.subheader("Full Pipeline")
    st.write("Run the complete pipeline: scrape + score + store + draft outreach.")
    if st.button("Run Full Pipeline"):
        with st.spinner("Running full pipeline..."):
            import subprocess
            result = subprocess.run(
                ["python", "-m", "src.main", "run", "--max-pages", str(max_pages)],
                capture_output=True, text=True, cwd=str(Path(__file__).parent),
            )
            if result.returncode == 0:
                st.success(result.stdout)
            else:
                st.error(result.stderr or result.stdout)
