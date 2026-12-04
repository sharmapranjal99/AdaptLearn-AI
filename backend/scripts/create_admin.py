"""Create (or reset) an admin account. Admins cannot self-register through the API.

Usage (from backend/):  python -m scripts.create_admin --email admin@school.edu --name "Site Admin"
The password is prompted for (not echoed) unless --password is given.
"""
import argparse
import getpass

from app.core.security import hash_password
from app.database import collections as C
from app.database.indexes import init_database
from app.database.mongo import get_database
from app.utils.common import utcnow


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Administrator")
    p.add_argument("--password")
    args = p.parse_args()
    password = args.password or getpass.getpass("Admin password (min 8 chars, letters+numbers): ")
    if len(password) < 8 or not any(c.isdigit() for c in password) or not any(c.isalpha() for c in password):
        raise SystemExit("Password must be at least 8 characters and contain letters and numbers")
    db = get_database()
    init_database(db)
    now = utcnow()
    db[C.USERS].update_one(
        {"email": args.email.lower()},
        {"$set": {"password_hash": hash_password(password), "full_name": args.name, "role": "admin", "is_active": True,
                  "updated_at": now},
         "$setOnInsert": {"email": args.email.lower(), "enrolled_subject_ids": [], "created_at": now}},
        upsert=True,
    )
    print(f"Admin account ready: {args.email.lower()}")


if __name__ == "__main__":
    main()
