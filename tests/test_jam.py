from fastapi.testclient import TestClient

from app.main import create_app


def test_create_and_fetch_jam_session() -> None:
    client = TestClient(create_app())

    res = client.post(
        '/api/jam',
        json={
            'mood': 'night',
            'playing': True,
            'position_seconds': 30.0,
            'playback_rate': 1.0,
            'host_name': 'Durgesh',
            'track': {
                'video_id': 'jfKfPfyJRdk',
                'title': 'midnight lofi',
                'artist': 'Lofi Girl',
                'genre': 'lo-fi',
                'mood': 'night',
                'duration_seconds': 200,
                'duration_label': '03:20',
                'bpm': 84,
                'emoji': '🌙',
            },
        },
    )
    assert res.status_code == 201
    created = res.json()
    code = created['code']
    assert created['max_participants'] == 2
    assert created['participant_count'] == 0
    assert created['playback']['track']['video_id'] == 'jfKfPfyJRdk'

    fetched = client.get(f'/api/jam/{code.lower()}')
    assert fetched.status_code == 200
    assert fetched.json()['code'] == code

    missing = client.get('/api/jam/NOPE-00')
    assert missing.status_code == 404


def test_jam_two_seat_limit_shared_dj_sync_and_voice_relay() -> None:
    client = TestClient(create_app())

    created = client.post('/api/jam', json={'mood': 'night', 'host_name': 'Aria'}).json()
    code = created['code']

    with client.websocket_connect(f'/ws/jam/{code}?name=Aria') as ws_a:
        state_a = ws_a.receive_json()
        assert state_a['type'] == 'jam_state'
        peer_a = state_a['self_peer_id']
        assert state_a['peers'] == []

        with client.websocket_connect(f'/ws/jam/{code}?name=Maya') as ws_b:
            joined = ws_a.receive_json()
            assert joined['type'] == 'jam_peer_joined'
            assert joined['peer']['name'] == 'Maya'
            assert joined['participant_count'] == 2

            state_b = ws_b.receive_json()
            assert state_b['type'] == 'jam_state'
            peer_b = state_b['self_peer_id']
            assert [p['peer_id'] for p in state_b['peers']] == [peer_a]

            # 3rd user rejected due to 2-seat cap
            with client.websocket_connect(f'/ws/jam/{code}?name=Kai') as ws_c:
                err = ws_c.receive_json()
                assert err == {'type': 'error', 'detail': 'Duo session is full.'}

            # Either peer (Maya) acts as Shared DJ -> sync broadcasts to Aria
            ws_b.send_json(
                {
                    'type': 'sync_update',
                    'mood': 'rain',
                    'playing': True,
                    'position_seconds': 54.0,
                    'playback_rate': 1.15,
                    'action_label': 'played Raindrops',
                    'track': {
                        'video_id': 'DWcJFNfaw9c',
                        'title': 'Raindrops',
                        'artist': 'Velvet Room',
                        'genre': 'r&b',
                        'mood': 'rain',
                        'duration_seconds': 210,
                        'duration_label': '03:30',
                        'bpm': 70,
                        'emoji': '🌧',
                    },
                }
            )
            sync_msg = ws_a.receive_json()
            assert sync_msg['type'] == 'jam_sync'
            assert sync_msg['from_name'] == 'Maya'
            assert sync_msg['playback']['playing'] is True
            assert sync_msg['playback']['track']['video_id'] == 'DWcJFNfaw9c'

            # Whispers & floating reactions
            ws_a.send_json({'type': 'whisper', 'text': 'this part hits ✨'})
            assert ws_b.receive_json() == {
                'type': 'jam_whisper',
                'from_peer_id': peer_a,
                'sender_name': 'Aria',
                'text': 'this part hits ✨',
            }

            ws_b.send_json({'type': 'react', 'emoji': '🫶'})
            assert ws_a.receive_json() == {
                'type': 'jam_react',
                'from_peer_id': peer_b,
                'sender_name': 'Maya',
                'emoji': '🫶',
            }

            # Soft voice mic state & WebRTC offer relay
            ws_b.send_json({'type': 'voice_state', 'mic_on': True, 'speaking': True})
            assert ws_a.receive_json() == {
                'type': 'jam_voice_state',
                'peer_id': peer_b,
                'mic_on': True,
                'speaking': True,
            }

            ws_a.send_json({'type': 'offer', 'description': {'type': 'offer', 'sdp': 'v=0-audio'}})
            assert ws_b.receive_json() == {
                'type': 'offer',
                'from_peer_id': peer_a,
                'description': {'type': 'offer', 'sdp': 'v=0-audio'},
            }
