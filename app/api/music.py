from fastapi import APIRouter, Depends, Query, Request

from app.models.music import MusicMoodListResponse, MusicTracksResponse
from app.services.music import MusicService

router = APIRouter(prefix='/music', tags=['music'])


def get_music_service(request: Request) -> MusicService:
    """Resolve the shared MusicService instance attached to app state."""
    return request.app.state.music


@router.get('/moods', response_model=MusicMoodListResponse)
async def list_music_moods(
    service: MusicService = Depends(get_music_service),
) -> MusicMoodListResponse:
    """Return available After Hours mood presets and genre chips."""
    return MusicMoodListResponse(
        moods=service.get_moods(),
        genres=service.get_genres(),
    )


@router.get('/tracks', response_model=MusicTracksResponse)
async def search_music_tracks(
    mood: str = Query(default='night', max_length=24),
    genre: str = Query(default='all', max_length=24),
    q: str = Query(default='', max_length=80),
    limit: int = Query(default=8, ge=1, le=15),
    service: MusicService = Depends(get_music_service),
) -> MusicTracksResponse:
    """Search YouTube Music tracks via ytmusicapi filtered by mood, genre, and query."""
    return await service.get_tracks(mood=mood, genre=genre, query=q, limit=limit)
