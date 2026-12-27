"""
CLI wrapper to wipe stale test pollution from the local SQLite dev DB and seed
clean, deduplicated AcmeAI benchmark projects (`python scripts/reset_dev_db.py`).
"""

import json
import os
import sys

# Ensure repository root is importable when run via `python scripts/reset_dev_db.py`
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.reset import reset_and_seed_dev_db  # noqa: E402


if __name__ == "__main__":
    no_seed = "--no-seed" in sys.argv
    result = reset_and_seed_dev_db(seed_demo=not no_seed)
    print(json.dumps(result, indent=2))
