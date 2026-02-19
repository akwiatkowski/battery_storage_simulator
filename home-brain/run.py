"""Home Brain — HA addon entry point."""

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from home_brain.config import load_config
from home_brain.main import run


def _load_dotenv() -> None:
    """Load .env file from repo root for local development."""
    env_path = Path(__file__).parent.parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def main() -> None:
    _load_dotenv()

    once = "--once" in sys.argv

    # Load config: HA addon reads /data/options.json, local dev uses config.local.json
    config = load_config()

    level = getattr(logging, config.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )

    logging.info("Home Brain v0.1.7 starting (dry_run=%s)", config.dry_run)
    asyncio.run(run(config, once=once))


if __name__ == "__main__":
    main()
