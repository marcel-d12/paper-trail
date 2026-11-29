"""Start the cockpit: uv run python -m server [--dataset practice] [--port 8765] [--readonly | --live]

Without a flag the transport is a mock with its own ledger and cache: nothing
can reach the counted API. ``--readonly`` shows the real request ledger and
the real documents and cannot send at all. ``--live`` is for Marcel to start
himself; it prints a PIN that every send needs.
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="use the counted API (needs the PIN printed at start)")
    mode.add_argument("--readonly", action="store_true", help="show the real ledger and documents; every send is refused")
    mode.add_argument("--rehearsal", action="store_true",
                      help="practise the whole flow offline: a mock that answers from the documents already on disk, from an empty ledger")
    args = parser.parse_args(argv)

    dataset_dir = REPO_ROOT / "data" / args.dataset
    if not dataset_dir.is_dir():
        print(f"No dataset folder {dataset_dir}", file=sys.stderr)
        return 2
    app = Cockpit(dataset_dir, live=args.live, readonly=args.readonly, rehearsal=args.rehearsal)
    server = make_server(app, args.port)
    print(f"Paper Trail cockpit: http://127.0.0.1:{args.port}/   dataset: {args.dataset}   mode: {app.mode.upper()}")
    if app.mode == "live":
        print(f"LIVE MODE. PIN for sending in this session: {app.pin}")
        print("Every confirmed send is a real, counted request. Both interface switches start off.")
        print("Accusations from the page: " + ("ON" if app.accuse_from_page else "off (terminal command only)")
              + ("; four eyes: a code by SMS is required for each one" if app.accuse_from_page and app.four_eyes else "") + ".")
    elif app.mode == "readonly":
        print("Read-only mode: the real request ledger and documents are shown; this server cannot send anything.")
    elif app.rehearsal:
        print("Rehearsal: nothing leaves this machine. Requests are answered from the documents already on disk "
              f"({len(app.client.transport.documents)} entries), starting from an empty ledger. An entry we never requested answers empty.")
    else:
        print("Mock mode: nothing leaves this machine. --readonly shows the real state, --live uses the counted API.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
