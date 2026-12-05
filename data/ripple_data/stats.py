import sqlite3

QUERIES = {
    "entities": "SELECT COUNT(*) FROM entity",
    "hubs": "SELECT COUNT(*) FROM entity WHERE is_hub = 1",
    "documents": "SELECT COUNT(*) FROM document",
    "claims": "SELECT COUNT(*) FROM claim",
    "edge_versions": "SELECT COUNT(*) FROM edge",
    "current_edges": "SELECT COUNT(*) FROM edge WHERE superseded_at IS NULL AND valid_to IS NULL",
    "inferred_current_edges": (
        "SELECT COUNT(*) FROM edge WHERE superseded_at IS NULL AND valid_to IS NULL "
        "AND inferred = 1"
    ),
    "events": "SELECT COUNT(*) FROM event",
    "events_with_reactions": "SELECT COUNT(DISTINCT event_id) FROM event_reaction",
    "market_states": "SELECT COUNT(DISTINCT entity_id) FROM market_state",
    "price_symbols": "SELECT COUNT(DISTINCT symbol) FROM price_bar",
    "price_bars": "SELECT COUNT(*) FROM price_bar",
    "model_params": "SELECT COUNT(*) FROM model_param",
    "ledger_entries": "SELECT COUNT(*) FROM forecast_ledger",
}
GROUPS = {
    "current_edges_by_type": (
        "SELECT type, COUNT(*) FROM edge WHERE superseded_at IS NULL AND valid_to IS NULL "
        "GROUP BY type"
    ),
    "current_edges_by_basis": (
        "SELECT exposure_basis, COUNT(*) FROM edge "
        "WHERE superseded_at IS NULL AND valid_to IS NULL GROUP BY exposure_basis"
    ),
    "events_by_class": "SELECT shock_class, COUNT(*) FROM event GROUP BY shock_class",
    "latest_market_state": "SELECT 'as_of', MAX(as_of) FROM market_state",
}


def collect_stats(connection: sqlite3.Connection) -> dict[str, object]:
    found: dict[str, object] = {}
    for name, query in QUERIES.items():
        found[name] = int(connection.execute(query).fetchone()[0])
    for name, query in GROUPS.items():
        found[name] = {str(r[0]): r[1] for r in connection.execute(query).fetchall()}
    return found


def render_stats(stats: dict[str, object]) -> list[str]:
    lines = []
    for name, value in stats.items():
        if isinstance(value, dict):
            inner = ", ".join(f"{k}={v}" for k, v in sorted(value.items()))
            lines.append(f"{name}: {inner}")
        else:
            lines.append(f"{name}: {value}")
    return lines
