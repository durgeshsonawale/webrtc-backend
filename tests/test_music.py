from fastapi.testclient import TestClient

from app.main import create_app
from app.services.music import MusicService


class FakeYTMusicClient:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.queries: list[str] = []

    def search(self, query: str, filter: str = 'songs', limit: int = 8):
        self.queries.append(query)
        if self.fail:
            raise RuntimeError('YouTube Music unreachable')
        return [
            {
                'videoId': 'vid123',
                'title': 'Midnight Skyline',
                'artists': [{'name': 'Velvet Wave'}],
                'album': {'name': 'After Hours LP'},
                'duration_seconds': 204,
                'duration': '3:24',
                'thumbnails': [{'url': 'https://img.example/thumb.jpg'}],
            }
        ]


def test_list_moods_and_genres() -> None:
    app = create_app()
    client = TestClient(app)

    res = client.get('/api/music/moods')
    assert res.status_code == 200
    body = res.json()
    mood_ids = [m['id'] for m in body['moods']]
    assert 'night' in mood_ids
    assert 'euphoria' in mood_ids
    assert 'lo-fi' in body['genres']
    assert 'synthwave' in body['genres']


def test_tracks_endpoint_uses_ytmusicapi_and_caches() -> None:
    app = create_app()
    fake_yt = FakeYTMusicClient()
    app.state.music = MusicService(yt_client=fake_yt)
    client = TestClient(app)

    res1 = client.get('/api/music/tracks?mood=night&genre=synthwave&q=neon')
    assert res1.status_code == 200
    data = res1.json()
    assert data['source'] == 'ytmusicapi'
    assert data['query'] == 'neon synthwave'
    assert len(data['tracks']) == 1
    assert data['tracks'][0]['video_id'] == 'vid123'
    assert data['tracks'][0]['artist'] == 'Velvet Wave'
    assert data['tracks'][0]['thumbnail_url'] == 'https://img.example/thumb.jpg'

    # Second identical call should serve from TTL cache
    res2 = client.get('/api/music/tracks?mood=night&genre=synthwave&q=neon')
    assert res2.status_code == 200
    assert len(fake_yt.queries) == 1


def test_tracks_endpoint_falls_back_when_ytmusic_fails() -> None:
    app = create_app()
    app.state.music = MusicService(yt_client=FakeYTMusicClient(fail=True))
    client = TestClient(app)

    res = client.get('/api/music/tracks?mood=rain&genre=r%26b')
    assert res.status_code == 200
    data = res.json()
    assert data['source'] == 'fallback'
    assert len(data['tracks']) >= 1


def test_active_listener_heartbeat_and_leave() -> None:
    app = create_app()
    client = TestClient(app)

    initial = client.get('/api/music/listeners')
    assert initial.status_code == 200
    assert initial.json() == {'active_listeners': 0}

    p1 = client.post('/api/music/listeners/ping', json={'client_id': 'user-tab-1', 'active': True})
    assert p1.status_code == 200
    assert p1.json() == {'active_listeners': 1}

    # Duplicate heartbeat from same listener keeps count at 1
    p1_dup = client.post('/api/music/listeners/ping', json={'client_id': 'user-tab-1', 'active': True})
    assert p1_dup.json() == {'active_listeners': 1}

    p2 = client.post('/api/music/listeners/ping', json={'client_id': 'user-tab-2', 'active': True})
    assert p2.json() == {'active_listeners': 2}

    leave = client.post('/api/music/listeners/ping', json={'client_id': 'user-tab-1', 'active': False})
    assert leave.json() == {'active_listeners': 1}
