"""Create (or update the role/password of) a user from the command line.

Self-registration only creates *viewers*, so use this to bootstrap the first admin:

    python -m scripts.create_user --email admin@example.org --name "Admin" --role admin
    (prompts for the password; or set GEOHEAT_NEW_USER_PASSWORD for automation)
"""

import argparse
import getpass
import os
import sys

from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User
from app.schemas.auth import RegisterRequest


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Administrator")
    p.add_argument("--role", choices=["viewer", "analyst", "admin"], default="admin")
    args = p.parse_args(argv)

    password = os.environ.get("GEOHEAT_NEW_USER_PASSWORD") or getpass.getpass("Password: ")
    try:
        body = RegisterRequest(name=args.name, email=args.email, password=password)
    except ValidationError as exc:
        sys.exit(f"Invalid input: {exc.errors()[0]['msg']}")

    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
        if user:
            user.role, user.password_hash, user.is_active = args.role, hash_password(password), True
            print(f"Updated {user.email}: role={args.role}")
        else:
            db.add(User(name=body.name, email=body.email.lower(), password_hash=hash_password(password),
                        role=args.role))
            print(f"Created {body.email.lower()} with role={args.role}")


if __name__ == "__main__":
    main()
