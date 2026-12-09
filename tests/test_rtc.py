from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app

client = TestClient(app)


def test_rtc_config_returns_default_stun_servers() -> None:
    response = client.get('/api/rtc-config')

    assert response.status_code == 200
    payload = response.json()
    assert len(payload['iceServers']) == 1
    stun_entry = payload['iceServers'][0]
    assert stun_entry['urls'] == [
        'stun:stun.l.google.com:19302',
        'stun:stun1.l.google.com:19302',
    ]
    assert 'username' not in stun_entry
    assert 'credential' not in stun_entry


def test_rtc_config_includes_turn_server_when_configured() -> None:
    custom_settings = Settings(
        stun_urls=['stun:stun.l.google.com:19302'],
        turn_urls=['turn:turn.example.com:3478'],
        turn_username='demo-user',
        turn_credential='demo-pass',
    )
    app.dependency_overrides[get_settings] = lambda: custom_settings
    try:
        response = client.get('/api/rtc-config')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert len(payload['iceServers']) == 2
    assert payload['iceServers'][1] == {
        'urls': ['turn:turn.example.com:3478'],
        'username': 'demo-user',
        'credential': 'demo-pass',
    }
