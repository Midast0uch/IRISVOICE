"""Relabel the agent's replies that were stored as the user's words (2026-12-08).

    python scripts/repair_turn_pair_producers.py            # dry run: count and show
    python scripts/repair_turn_pair_producers.py --apply    # relabel (backend stopped)

Before backend/agent/mcm_protocol/actions/pacman_fragment.py split long turn pairs, a
pair "User: ...\\nAssistant: ..." longer than one chunk was cut into windows that ALL
carried tool_name 'user_turn'. A window with no "User:" prefix holds only the agent's
reply, yet recall labelled it "the user stated" (measured: 58 of 98 user_turn rows).

This relabels exactly those rows: tool_name 'user_turn', content not starting with
"User:" and holding no "Assistant:" marker -> tool_name 'assistant_turn' (producer
agent_step, weight 0.5). Rows that start with "User:" are untouched (a pair that fit one
chunk, or the first window of a long user statement). Writes go through db.app_write
only. Idempotent: a second run finds nothing. Run with the backend stopped.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts._app_store import app_store_path  # noqa: E402

WHERE = ("tool_name = 'user_turn' AND content NOT LIKE 'User:%' "
         "AND content NOT LIKE '%Assistant:%'")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    ap.add_argument("--apply", action="store_true", help="relabel (default: dry run)")
    args = ap.parse_args()
    path = app_store_path()
    if args.apply:
        from backend.memory.db import app_write, open_encrypted_memory

        conn = open_encrypted_memory(path, b"")
    else:
        from backend.memory.db import open_store_read_only

        conn = open_store_read_only(path)
    try:
        total = conn.execute("SELECT COUNT(*) FROM context_chunks WHERE tool_name = 'user_turn'").fetchone()[0]
        rows = conn.execute(f"SELECT id, substr(content, 1, 120) FROM context_chunks WHERE {WHERE}").fetchall()
        print(f"store: {path}")
        print(f"user_turn rows: {total}; the agent's reply under the user's label: {len(rows)}")
        for rid, head in rows[:8]:
            print(f"  {rid}: {head.replace(chr(10), ' ')}")
        if not args.apply:
            print("dry run - nothing changed (--apply relabels them as assistant_turn)")
            return 0
        if rows:
            app_write(conn, f"UPDATE context_chunks SET tool_name = 'assistant_turn' WHERE {WHERE}")
        left = conn.execute(f"SELECT COUNT(*) FROM context_chunks WHERE {WHERE}").fetchone()[0]
        print(f"relabelled {len(rows)} row(s); left: {left}")
        return 0 if left == 0 else 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
