from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.jam import rest_router as jam_rest_router
from app.api.jam import ws_router as jam_ws_router
from app.api.music import router as music_router
from app.api.rooms import rest_router as rooms_rest_router
from app.api.rooms import ws_router as rooms_ws_router
from app.api.rtc import router as rtc_router
from app.api.ws import router as ws_router
from app.core.config import get_settings
from app.services.jam import JamManager
from app.services.matchmaking import MatchmakingManager
from app.services.music import MusicService
from app.services.rooms import RoomManager


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
    )
    application.state.matchmaking = MatchmakingManager()
    application.state.rooms = RoomManager()
    application.state.music = MusicService()
    application.state.jam = JamManager()

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=['*'],
        allow_headers=['*'],
    )

    application.include_router(health_router, prefix=settings.api_prefix)
    application.include_router(rtc_router, prefix=settings.api_prefix)
    application.include_router(rooms_rest_router, prefix=settings.api_prefix)
    application.include_router(music_router, prefix=settings.api_prefix)
    application.include_router(jam_rest_router, prefix=settings.api_prefix)
    application.include_router(ws_router)
    application.include_router(rooms_ws_router)
    application.include_router(jam_ws_router)
    return application


app = create_app()
