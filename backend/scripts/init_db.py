"""Create collections, JSON-schema validators and indexes.

Usage (from backend/):  python -m scripts.init_db
"""
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.indexes import init_database
from app.database.mongo import get_database


def main() -> None:
    configure_logging("INFO")
    db = get_database()
    db.command("ping")
    init_database(db)
    print(f"Database '{get_settings().mongodb_db}' initialised with collections: {sorted(db.list_collection_names())}")


if __name__ == "__main__":
    main()
