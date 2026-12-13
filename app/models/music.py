from typing import Literal

from pydantic import BaseModel, Field


class MoodPreset(BaseModel):
    """Curated solo-date listening mood preset."""

    id: str
    label: str
    bpm_label: str
    accent_a: str
    accent_b: str
    default_query: str


class MusicTrack(BaseModel):
    """Normalized track metadata returned by ytmusicapi or fallback catalog."""

    video_id: str
    title: str
    artist: str
    album: str | None = None
    genre: str
    mood: str
    duration_seconds: int = Field(default=195, ge=0)
    duration_label: str = '03:15'
    thumbnail_url: str | None = None
    bpm: int = Field(default=90, ge=40, le=220)
    emoji: str = '🎵'


class MusicMoodListResponse(BaseModel):
    """Available moods and genres for the After Hours solo-date player."""

    moods: list[MoodPreset]
    genres: list[str]


class MusicTracksResponse(BaseModel):
    """Search/feed results for a given mood, genre, and query."""

    mood: str
    genre: str
    query: str
    source: Literal['ytmusicapi', 'fallback']
    tracks: list[MusicTrack]


class ListenerHeartbeatRequest(BaseModel):
    """Presence ping sent by an After Hours listener session."""

    client_id: str = Field(min_length=4, max_length=64)
    active: bool = True


class ListenerCountResponse(BaseModel):
    """Current count of active After Hours listeners."""

    active_listeners: int = Field(ge=0)
