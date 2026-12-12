"""Entrypoint used by the frozen Windows application."""

import sys


if __name__ == "__main__":
    if sys.argv[1:2] == ["--package-smoke"]:
        from package_smoke import run

        sys.exit(run())

    from aerostudio.__main__ import main

    sys.exit(main())
