"""Worker entrypoint: `python -m app.worker routing|delivery|sweeper`."""

import sys


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or args[0] not in {"routing", "delivery", "sweeper"}:
        print("Usage: python -m app.worker <routing|delivery|sweeper>", file=sys.stderr)
        return 2
    print(f"Worker '{args[0]}' is not implemented yet (scheduled for later phases).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
