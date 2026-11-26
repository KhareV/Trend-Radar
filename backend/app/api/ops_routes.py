"""Private health view and explicit disposable verification jobs; no scan handler."""
from fastapi import APIRouter, HTTPException
from app.ops.config import OpsError
from app.ops.contracts import HealthResponse, OpsErrorResponse

router = APIRouter(prefix="/api/v2/ops", tags=["private-operations"])


@router.get("/health", response_model=HealthResponse, responses={403:{"model":OpsErrorResponse},503:{"model":OpsErrorResponse}})
def operational_health():
    from app.ops.service import health
    from app.main import OPTIONAL_COMPONENTS
    try:
        return health(OPTIONAL_COMPONENTS)
    except OpsError as exc:
        raise HTTPException(exc.status, detail={"schema_version":"P20_V1", "code":exc.code}) from None


from app.ops.contracts import VerifyJobRequest, VerifyJobResponse

@router.post("/jobs/verify", response_model=VerifyJobResponse, responses={403:{"model":OpsErrorResponse},429:{"model":OpsErrorResponse},503:{"model":OpsErrorResponse}})
def enqueue_fixture_verification(body: VerifyJobRequest):
    """Explicit disposable immutable-generation verification, never a data scan."""
    from app.ops.runtime import enqueue
    from app.ops.jobs import JobBusy, JobLimit
    try:
        job = enqueue(body.idempotency_key)
        return VerifyJobResponse(job_id=job.job_id,state=job.state)
    except (OpsError, JobBusy, JobLimit) as exc:
        code=exc.code if isinstance(exc,OpsError) else "JOB_STORE_BUSY" if isinstance(exc,JobBusy) else "JOB_LIMIT"
        raise HTTPException(exc.status if isinstance(exc,OpsError) else 503 if isinstance(exc,JobBusy) else 429, detail={"schema_version":"P20_V1", "code":code}) from None
