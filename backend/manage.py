#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import sys


def main() -> None:
    # Environment selection is explicit (T016 rev. 2026-12-12): DJANGO_SETTINGS_MODULE comes from
    # the real environment, `.env`, or `--settings`. There is no default environment.
    from config.env import load_dotenv

    load_dotenv()
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
