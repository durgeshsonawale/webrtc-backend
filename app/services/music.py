import time
from typing import Any, Protocol

from starlette.concurrency import run_in_threadpool

from app.models.music import MoodPreset, MusicTrack, MusicTracksResponse

GENRE_OPTIONS: list[str] = [
    'all',
    'lo-fi',
    'synthwave',
    'r&b',
    'ambient',
    'electronic',
    'hip-hop',
    'house',
]

MOOD_PRESETS: list[MoodPreset] = [
    MoodPreset(
        id='night',
        label='late night',
        bpm_label='84 BPM',
        accent_a='#a855f7',
        accent_b='#38f9d7',
        default_query='late night chill synth lofi',
    ),
    MoodPreset(
        id='main',
        label='main character',
        bpm_label='112 BPM',
        accent_a='#ff4818',
        accent_b='#ffbe0b',
        default_query='confident indie pop electronic groove',
    ),
    MoodPreset(
        id='focus',
        label='soft focus',
        bpm_label='76 BPM',
        accent_a='#4361ee',
        accent_b='#6ee7b7',
        default_query='deep focus ambient study instrumental',
    ),
    MoodPreset(
        id='rain',
        label='rainy heart',
        bpm_label='70 BPM',
        accent_a='#ff2e63',
        accent_b='#64dfdf',
        default_query='moody soulful r&b rainy lofi',
    ),
    MoodPreset(
        id='euphoria',
        label='euphoria',
        bpm_label='124 BPM',
        accent_a='#38f9d7',
        accent_b='#f15bb5',
        default_query='uplifting melodic house electronic',
    ),
]

_MOOD_MAP: dict[str, MoodPreset] = {preset.id: preset for preset in MOOD_PRESETS}
_MOOD_EMOJI: dict[str, str] = {
    'night': '🌙',
    'main': '🔥',
    'focus': '🌊',
    'rain': '🌧',
    'euphoria': '⚡',
}
_MOOD_BPM: dict[str, int] = {
    'night': 84,
    'main': 112,
    'focus': 76,
    'rain': 70,
    'euphoria': 124,
}

FALLBACK_TRACKS: list[MusicTrack] = [
    MusicTrack(
        video_id='jfKfPfyJRdk',
        title='lofi hip hop radio - beats to relax/study to',
        artist='Lofi Girl',
        genre='lo-fi',
        mood='night',
        duration_seconds=204,
        duration_label='03:24',
        bpm=84,
        emoji='🌙',
    ),
    MusicTrack(
        video_id='4xDzrJKXOOY',
        title='synthwave radio - chill synth / retro beats',
        artist='Lofi Girl Synthwave',
        genre='synthwave',
        mood='night',
        duration_seconds=218,
        duration_label='03:38',
        bpm=88,
        emoji='✨',
    ),
    MusicTrack(
        video_id='5yx6BWlEVcY',
        title='chillhop radio - jazzy & lofi hip hop beats',
        artist='Chillhop Music',
        genre='hip-hop',
        mood='rain',
        duration_seconds=195,
        duration_label='03:15',
        bpm=74,
        emoji='🌧',
    ),
    MusicTrack(
        video_id='7NOSDKb0HlU',
        title='deep focus ambient soundscapes',
        artist='Ambient Waves',
        genre='ambient',
        mood='focus',
        duration_seconds=242,
        duration_label='04:02',
        bpm=76,
        emoji='🌊',
    ),
    MusicTrack(
        video_id='DWcJFNfaw9c',
        title='midnight r&b soul session',
        artist='Velvet Room',
        genre='r&b',
        mood='rain',
        duration_seconds=210,
        duration_label='03:30',
        bpm=70,
        emoji='🕯',
    ),
    MusicTrack(
        video_id='MVPTGNGiI-4',
        title='main character rooftop synth',
        artist='Solaris FM',
        genre='house',
        mood='main',
        duration_seconds=188,
        duration_label='03:08',
        bpm=112,
        emoji='🔥',
    ),
    MusicTrack(
        video_id='rUxyKA_-grg',
        title='euphoric melodic electronic mix',
        artist='Prism Club',
        genre='electronic',
        mood='euphoria',
        duration_seconds=198,
        duration_label='03:18',
        bpm=124,
        emoji='⚡',
    ),
]


class YTMusicClientProtocol(Protocol):
    """Minimal protocol for a ytmusicapi YTMusic client."""

    def search(self, query: str, filter: str = 'songs', limit: int = 8) -> list[dict[str, Any]]:
        ...


class MusicService:
    """Fetches mood and genre tracks using ytmusicapi with short TTL caching."""

    def __init__(
        self,
        yt_client: YTMusicClientProtocol | None = None,
        cache_ttl_seconds: int = 300,
        listener_ttl_seconds: int = 45,
    ) -> None:
        self._yt_client = yt_client
        self._cache_ttl = cache_ttl_seconds
        self._listener_ttl = listener_ttl_seconds
        self._cache: dict[tuple[str, str, str, int], tuple[float, MusicTracksResponse]] = {}
        self._listeners: dict[str, float] = {}

    def get_moods(self) -> list[MoodPreset]:
        return MOOD_PRESETS

    def get_genres(self) -> list[str]:
        return GENRE_OPTIONS

    def _prune_expired_listeners(self, now: float) -> None:
        expired = [
            cid for cid, seen_at in self._listeners.items() if now - seen_at >= self._listener_ttl
        ]
        for cid in expired:
            del self._listeners[cid]

    def touch_listener(self, client_id: str, active: bool = True) -> int:
        """Update listener heartbeat or remove on leave, returning active listener count."""
        now = time.monotonic()
        self._prune_expired_listeners(now)
        if active:
            self._listeners[client_id] = now
        else:
            self._listeners.pop(client_id, None)
        return len(self._listeners)

    def get_active_listener_count(self) -> int:
        """Return count of non-expired After Hours listeners."""
        self._prune_expired_listeners(time.monotonic())
        return len(self._listeners)

    async def get_tracks(
        self,
        mood: str = 'night',
        genre: str = 'all',
        query: str = '',
        limit: int = 8,
    ) -> MusicTracksResponse:
        normalized_mood = mood if mood in _MOOD_MAP else 'night'
        normalized_genre = genre.strip().lower() or 'all'
        cleaned_query = query.strip()
        bounded_limit = max(1, min(limit, 15))

        cache_key = (normalized_mood, normalized_genre, cleaned_query.lower(), bounded_limit)
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and now - cached[0] < self._cache_ttl:
            return cached[1]

        search_term = self._build_search_term(normalized_mood, normalized_genre, cleaned_query)
        tracks: list[MusicTrack] = []
        source: str = 'ytmusicapi'

        try:
            raw_items = await run_in_threadpool(self._search_sync, search_term, bounded_limit)
            tracks = self._normalize_results(raw_items, normalized_mood, normalized_genre)
        except Exception:
            tracks = []

        if not tracks:
            source = 'fallback'
            tracks = self._fallback_tracks(normalized_mood, normalized_genre, cleaned_query)

        response = MusicTracksResponse(
            mood=normalized_mood,
            genre=normalized_genre,
            query=search_term,
            source='ytmusicapi' if source == 'ytmusicapi' else 'fallback',
            tracks=tracks,
        )
        self._cache[cache_key] = (now, response)
        return response

    def _get_client(self) -> YTMusicClientProtocol:
        if self._yt_client is None:
            from ytmusicapi import YTMusic

            self._yt_client = YTMusic()
        return self._yt_client

    def _search_sync(self, search_term: str, limit: int) -> list[dict[str, Any]]:
        client = self._get_client()
        results = client.search(search_term, filter='songs', limit=limit)
        return list(results or [])

    def _build_search_term(self, mood: str, genre: str, query: str) -> str:
        if query:
            if genre != 'all' and genre not in query.lower():
                return f'{query} {genre}'
            return query
        base = _MOOD_MAP[mood].default_query
        if genre != 'all':
            return f'{genre} {base}'
        return base

    def _normalize_results(
        self,
        raw_items: list[dict[str, Any]],
        mood: str,
        genre: str,
    ) -> list[MusicTrack]:
        normalized: list[MusicTrack] = []
        seen_ids: set[str] = set()
        resolved_genre = genre if genre != 'all' else 'indie'
        default_bpm = _MOOD_BPM.get(mood, 90)
        emoji = _MOOD_EMOJI.get(mood, '🎵')

        for item in raw_items:
            video_id = str(item.get('videoId') or '').strip()
            title = str(item.get('title') or '').strip()
            if not video_id or not title or video_id in seen_ids:
                continue
            seen_ids.add(video_id)

            artists = item.get('artists') or []
            artist_names = [
                str(a.get('name')).strip()
                for a in artists
                if isinstance(a, dict) and a.get('name')
            ]
            artist_text = ', '.join(artist_names) if artist_names else 'YouTube Music'

            album_raw = item.get('album')
            album_name = (
                str(album_raw.get('name')).strip()
                if isinstance(album_raw, dict) and album_raw.get('name')
                else None
            )

            duration_seconds = int(item.get('duration_seconds') or 0)
            duration_label = str(item.get('duration') or '').strip()
            if duration_seconds <= 0 and duration_label:
                duration_seconds = _parse_duration_label(duration_label)
            if duration_seconds <= 0:
                duration_seconds = 195
            if not duration_label:
                duration_label = _format_seconds(duration_seconds)

            thumbnails = item.get('thumbnails') or []
            thumbnail_url = None
            if isinstance(thumbnails, list) and thumbnails:
                last_thumb = thumbnails[-1]
                if isinstance(last_thumb, dict) and last_thumb.get('url'):
                    thumbnail_url = str(last_thumb['url'])

            normalized.append(
                MusicTrack(
                    video_id=video_id,
                    title=title,
                    artist=artist_text,
                    album=album_name,
                    genre=resolved_genre,
                    mood=mood,
                    duration_seconds=duration_seconds,
                    duration_label=duration_label,
                    thumbnail_url=thumbnail_url,
                    bpm=default_bpm,
                    emoji=emoji,
                )
            )
        return normalized

    def _fallback_tracks(self, mood: str, genre: str, query: str) -> list[MusicTrack]:
        q_lower = query.lower()
        matches = [
            track
            for track in FALLBACK_TRACKS
            if (genre == 'all' or track.genre == genre)
            and (
                not q_lower
                or q_lower in track.title.lower()
                or q_lower in track.artist.lower()
                or q_lower in track.genre.lower()
            )
        ]
        if not matches:
            matches = list(FALLBACK_TRACKS)
        matches.sort(key=lambda t: (t.mood != mood, t.genre != genre))
        return matches


def _parse_duration_label(label: str) -> int:
    parts = label.split(':')
    if not all(p.isdigit() for p in parts):
        return 0
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total


def _format_seconds(seconds: int) -> str:
    mins, secs = divmod(max(0, seconds), 60)
    return f'{mins:02d}:{secs:02d}'
