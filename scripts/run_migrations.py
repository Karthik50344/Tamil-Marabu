"""Controlled migration step for deployments (run ONCE per release, never from every app worker):
    python -m scripts.run_migrations            # upgrade head
    python -m scripts.run_migrations --check    # fail if the database is not at head
"""
import subprocess
import sys


def main() -> None:
    if "--check" in sys.argv:
        sys.exit(subprocess.call([sys.executable, "-m", "alembic", "check"]))
    sys.exit(subprocess.call([sys.executable, "-m", "alembic", "upgrade", "head"]))


if __name__ == "__main__":
    main()
