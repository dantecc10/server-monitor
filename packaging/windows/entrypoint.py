"""Windows entry point: default to the web dashboard (GTK is unavailable)."""

import sys

from server_monitor.__main__ import main

if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.argv.append("--web")
    main()
