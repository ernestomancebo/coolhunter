"""A throwaway Postgres for the suite, started through testcontainers.

`should_start_postgres` is the decision and needs no Docker. The two functions
below it are the thin part that talks to the daemon.
"""

URL_VARIABLE = "COOLHUNTER_TEST_DATABASE_URL"
OPT_OUT_VARIABLE = "COOLHUNTER_TESTCONTAINERS"
IMAGE = "postgres:17-alpine"
_OFF = {"0", "false", "no", "off"}


def should_start_postgres(
    env, docker_available: bool, *, listing: bool = False
) -> bool:
    """True when the suite should start its own Postgres.

    A database the person already points at wins, as does the opt-out; nothing
    starts when pytest only lists tests or Docker is out of reach.
    """
    if env.get(URL_VARIABLE):
        return False
    if env.get(OPT_OUT_VARIABLE, "").strip().lower() in _OFF:
        return False
    return docker_available and not listing


def docker_reachable() -> bool:
    try:
        import docker

        docker.from_env(timeout=5).ping()
    except Exception:  # noqa: BLE001 - any Docker failure means "not available"
        return False
    return True


def start_postgres():
    """Start the container and return it with a psycopg URL; None if it cannot start."""
    try:
        from testcontainers.community.postgres import PostgresContainer

        container = PostgresContainer(
            IMAGE,
            username="coolhunter",
            password="coolhunter",
            dbname="coolhunter_test",
            driver=None,
        )
        container.start()
    except Exception:  # noqa: BLE001 - a missing daemon or image must never fail the run
        return None
    return container, container.get_connection_url()
