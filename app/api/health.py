from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.services.matchmaking import MatchmakingManager

router = APIRouter(tags=['health'])


class HealthResponse(BaseModel):
    """Response schema returned by the service health check endpoint."""

    status: str
    service: str
    version: str
    environment: str


class StatsResponse(BaseModel):
    """Snapshot of currently connected and waiting peers."""

    online_count: int
    waiting_count: int


@router.get('/health', response_model=HealthResponse)
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Verify the FastAPI server is running and reachable by the Angular frontend."""
    return HealthResponse(
        status='ok',
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )


@router.get('/stats', response_model=StatsResponse)
async def get_stats(request: Request) -> StatsResponse:
    """Return live counts of connected users and peers waiting for a match."""
    manager: MatchmakingManager = request.app.state.matchmaking
    online_count, waiting_count = await manager.get_stats()
    return StatsResponse(online_count=online_count, waiting_count=waiting_count)
