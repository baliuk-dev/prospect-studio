"""Job type -> handler. New job types (enrichment, export...) are registered here."""
from app.models.job import JobType
from app.services.discovery.orchestrator import make_discovery_handler
from app.services.verification.orchestrator import make_verification_handler
from app.workers.runner import Handler


def default_handlers() -> dict[str, Handler]:
    return {
        JobType.DISCOVERY: make_discovery_handler(),
        JobType.VERIFICATION: make_verification_handler(),
    }
