"""Line-oriented command-line interface for the persistent key-value store."""

import sys

from kvstore import CommandError, Database


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    try:
        database = Database("data.db")
    except (OSError, ValueError) as error:
        print(f"Unable to open database: {error}", file=sys.stderr)
        return 1

    for line in sys.stdin:
        try:
            response = database.execute(line)
        except CommandError as error:
            response = [f"ERR {error}"]

        if response is None:
            break
        for item in response:
            print(item)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
