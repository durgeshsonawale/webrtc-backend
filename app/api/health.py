from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings

router = APIRouter(tags=['health'])


class HealthResponse(BaseModel):
    """Response schema returned by the service health check endpoint."""

    status: str
    service: str
    version: str
    environment: str


@router.get('/health', response_model=HealthResponse)
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Verify the FastAPI server is running and reachable by the Angular frontend."""
    return HealthResponse(
        status='ok',
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )
