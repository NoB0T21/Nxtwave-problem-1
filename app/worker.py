"""Worker entrypoint: `python -m app.worker routing|delivery|sweeper`."""

import asyncio
import sys

from app.features.delivery.consumer import run_delivery_worker
from app.features.feedback.sweeper import run_sweeper_worker
from app.features.routing.consumer import run_routing_worker


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or args[0] not in {"routing", "delivery", "sweeper"}:
        print("Usage: python -m app.worker <routing|delivery|sweeper>", file=sys.stderr)
        return 2

    mode = args[0]
    if mode == "routing":
        asyncio.run(run_routing_worker())
        return 0
    if mode == "delivery":
        asyncio.run(run_delivery_worker())
        return 0
    if mode == "sweeper":
        asyncio.run(run_sweeper_worker())
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
