"""Worker entrypoint — placeholder for PR-001.

PR-002 (Stage 0 foundations) turns this into the real background-worker
process (jobs, scheduling, graceful shutdown). Kept importable so CI and
deployment manifests can reference it from day one.
"""

import logging

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("synkra-civic worker starting — no jobs configured yet (Stage 0 placeholder)")


if __name__ == "__main__":
    main()
