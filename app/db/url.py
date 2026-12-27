"""
Database URL normalization helpers for SQLite (local/test) and PostgreSQL (Neon / Render / Cloud Run).

Ensures `postgres://` or `postgresql://` schemes resolve cleanly to `postgresql+psycopg://`
and appends `sslmode=require` on non-local PostgreSQL hosts without duplicating existing query params.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_LOCAL_POSTGRES_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


def normalize_database_url(raw_url: str) -> str:
    """
    Normalizes DATABASE_URL for SQLAlchemy + Alembic + psycopg3:
    - Preserves `sqlite://...` URLs verbatim.
    - Converts `postgres://` and `postgresql://` to `postgresql+psycopg://`.
    - Appends `sslmode=require` for non-local PostgreSQL hosts if `sslmode` is not already present,
      preserving all existing query parameters (e.g. `sslmode`, `channel_binding`) without duplication.
    """
    url = (raw_url or "").strip()
    if not url or url.startswith("sqlite"):
        return url

    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme in {"postgres", "postgresql"}:
        scheme = "postgresql+psycopg"
    elif scheme.startswith("postgres+"):
        scheme = "postgresql+" + scheme.split("+", 1)[1]

    if not scheme.startswith("postgresql"):
        return url

    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    existing_keys = {k.lower() for k, _ in query_pairs}
    hostname = (parts.hostname or "").lower()

    if hostname not in _LOCAL_POSTGRES_HOSTS and "sslmode" not in existing_keys:
        query_pairs.append(("sslmode", "require"))

    new_query = urlencode(query_pairs)
    return urlunsplit((scheme, parts.netloc, parts.path, new_query, parts.fragment))


def is_sqlite_url(url: str) -> bool:
    """Returns True when the normalized URL targets SQLite."""
    return normalize_database_url(url).startswith("sqlite")


def is_postgres_url(url: str) -> bool:
    """Returns True when the normalized URL targets PostgreSQL."""
    return normalize_database_url(url).startswith("postgresql")
