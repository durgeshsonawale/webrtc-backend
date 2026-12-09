from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check_returns_ok() -> None:
    response = client.get('/api/health')

    assert response.status_code == 200
    payload = response.json()
    assert payload['status'] == 'ok'
    assert payload['service'] == 'PeerStream Signaling API'
    assert payload['version'] == '0.1.0'


def test_health_check_allows_angular_dev_cors() -> None:
    response = client.get(
        '/api/health',
        headers={'Origin': 'http://localhost:4200'},
    )

    assert response.status_code == 200
    assert response.headers.get('access-control-allow-origin') == 'http://localhost:4200'


def test_stats_returns_live_online_and_waiting_counts() -> None:
    response = client.get('/api/stats')

    assert response.status_code == 200
    assert response.json() == {'online_count': 0, 'waiting_count': 0}
