#!/usr/bin/env python3

import sys

from codex_ads.cli import main as ads_main


def main() -> None:
    ads_main(["report", *sys.argv[1:]])


if __name__ == "__main__":
    main()
