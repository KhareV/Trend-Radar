"""Read-only methodology metadata; candidate outputs are never public here."""
from fastapi import APIRouter
from app.quant.methods import methodology_registry

router = APIRouter(prefix="/api/v2/quant", tags=["quant-methodology"])


@router.get("/methodologies")
def list_methodologies() -> dict:
    return {"methods": [item.as_dict() for item in methodology_registry().values()],
            "candidate_output_mode": "DISABLED",
            "rights_mode": "SYNTHETIC_ONLY"}
