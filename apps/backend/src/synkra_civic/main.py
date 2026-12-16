"""Application entrypoint — minimal skeleton for PR-001.

PR-002 (Stage 0 foundations) replaces this with the real app factory:
settings, async DB session, Keycloak-aware auth, structured logging with
correlation IDs and ``/health/live`` + ``/health/ready`` endpoints.
"""

from fastapi import FastAPI

app = FastAPI(
    title="Synkra Civic API",
    version="0.1.0",
    description=(
        "Multi-tenant municipal service-request platform. "
        "Skeleton only — features land in Stage 1+ PRs."
    ),
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
