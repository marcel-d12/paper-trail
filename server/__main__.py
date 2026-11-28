"""Start the cockpit: uv run python -m server [--dataset practice] [--port 8765] [--live]

Without ``--live`` nothing can reach the counted API: the transport is a mock
with its own ledger and cache. ``--live`` is for Marcel to start himself; it
prints a PIN that every send needs.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from server.app import REPO_ROOT, Cockpit, make_server


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m server", description="Paper Trail cockpit (local only)")
    parser.add_argument("--dataset", default="practice", help="folder name under data/")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--live", action="store_true", help="use the counted API (needs the PIN printed at start)")
    args = parser.parse_args(argv)

    dataset_dir = REPO_ROOT / "data" / args.dataset
    if not dataset_dir.is_dir():
        print(f"No dataset folder {dataset_dir}", file=sys.stderr)
        return 2
    app = Cockpit(dataset_dir, live=args.live)
    server = make_server(app, args.port)
    print(f"Paper Trail cockpit: http://127.0.0.1:{args.port}/   dataset: {args.dataset}   mode: {app.mode.upper()}")
    if app.mode == "live":
        print(f"LIVE MODE. PIN for sending in this session: {app.pin}")
        print("Every confirmed send is a real, counted request. Both interface switches start off.")
    else:
        print("Mock mode: nothing leaves this machine. Start with --live for the counted API.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
