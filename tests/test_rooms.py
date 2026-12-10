from fastapi.testclient import TestClient

from app.main import create_app


def test_create_list_and_private_room_visibility() -> None:
    client = TestClient(create_app())

    pub_res = client.post(
        '/api/rooms',
        json={
            'topic': '  WebRTC Mesh Deep Dive  ',
            'tags': ['WebRTC', 'angular', 'webrtc', 'extra1', 'extra2'],
            'max_participants': 4,
            'visibility': 'public',
        },
    )
    assert pub_res.status_code == 201
    pub_room = pub_res.json()
    assert pub_room['topic'] == 'WebRTC Mesh Deep Dive'
    assert pub_room['tags'] == ['webrtc', 'angular', 'extra1']
    assert pub_room['max_participants'] == 4

    priv_res = client.post(
        '/api/rooms',
        json={'topic': 'Private Design Sync', 'max_participants': 3, 'visibility': 'private'},
    )
    assert priv_res.status_code == 201
    priv_room = priv_res.json()

    list_res = client.get('/api/rooms')
    assert list_res.status_code == 200
    listed_ids = [r['id'] for r in list_res.json()['rooms']]
    assert pub_room['id'] in listed_ids
    assert priv_room['id'] not in listed_ids

    # Invite link lookup still works for private rooms
    get_priv = client.get(f"/api/rooms/{priv_room['id']}")
    assert get_priv.status_code == 200
    assert get_priv.json()['topic'] == 'Private Design Sync'

    missing = client.get('/api/rooms/rm-doesnotexist')
    assert missing.status_code == 404


def test_room_capacity_limit_and_mesh_signaling() -> None:
    app = create_app()
    client = TestClient(app)

    room = client.post(
        '/api/rooms',
        json={'topic': 'Two Person Limit', 'max_participants': 2, 'visibility': 'public'},
    ).json()
    room_id = room['id']

    with client.websocket_connect(f'/ws/rooms/{room_id}?name=Aarav') as ws_a:
        state_a = ws_a.receive_json()
        assert state_a['type'] == 'room_state'
        peer_a = state_a['self_peer_id']
        assert state_a['peers'] == []
        assert state_a['room']['participants'][0]['host'] is True

        with client.websocket_connect(f'/ws/rooms/{room_id}?name=Maya') as ws_b:
            joined_notice = ws_a.receive_json()
            assert joined_notice['type'] == 'peer_joined'
            assert joined_notice['peer']['name'] == 'Maya'
            assert joined_notice['participant_count'] == 2

            state_b = ws_b.receive_json()
            assert state_b['type'] == 'room_state'
            peer_b = state_b['self_peer_id']
            assert [p['peer_id'] for p in state_b['peers']] == [peer_a]

            # 3rd peer is rejected because max_participants == 2
            with client.websocket_connect(f'/ws/rooms/{room_id}?name=Liam') as ws_c:
                err = ws_c.receive_json()
                assert err == {'type': 'error', 'detail': 'Room is full.'}

            # Targeted mesh offer / answer / ice relay
            ws_b.send_json(
                {
                    'type': 'offer',
                    'to_peer_id': peer_a,
                    'description': {'type': 'offer', 'sdp': 'v=0-offer'},
                }
            )
            relayed_offer = ws_a.receive_json()
            assert relayed_offer == {
                'type': 'offer',
                'from_peer_id': peer_b,
                'description': {'type': 'offer', 'sdp': 'v=0-offer'},
            }

            ws_a.send_json(
                {
                    'type': 'answer',
                    'to_peer_id': peer_b,
                    'description': {'type': 'answer', 'sdp': 'v=0-answer'},
                }
            )
            assert ws_b.receive_json() == {
                'type': 'answer',
                'from_peer_id': peer_a,
                'description': {'type': 'answer', 'sdp': 'v=0-answer'},
            }

            # Media state & group chat broadcast
            ws_a.send_json(
                {
                    'type': 'media_state',
                    'muted': True,
                    'cam_on': False,
                    'hand_raised': True,
                    'screen_sharing': False,
                }
            )
            assert ws_b.receive_json() == {
                'type': 'peer_state',
                'peer_id': peer_a,
                'muted': True,
                'cam_on': False,
                'hand_raised': True,
                'screen_sharing': False,
            }

            ws_b.send_json({'type': 'chat', 'text': 'Hello room!'})
            assert ws_a.receive_json() == {
                'type': 'chat',
                'from_peer_id': peer_b,
                'sender_name': 'Maya',
                'text': 'Hello room!',
            }

        # Maya left -> Aarav sees peer_left
        left_notice = ws_a.receive_json()
        assert left_notice == {
            'type': 'peer_left',
            'peer_id': peer_b,
            'name': 'Maya',
            'participant_count': 1,
            'new_host_peer_id': None,
        }

    # All peers left -> ephemeral room is cleaned up
    assert client.get(f'/api/rooms/{room_id}').status_code == 404


def test_host_promotion_when_host_leaves() -> None:
    client = TestClient(create_app())
    room_id = client.post('/api/rooms', json={'topic': 'Host Handoff'}).json()['id']

    with client.websocket_connect(f'/ws/rooms/{room_id}?name=HostUser') as ws_host:
        ws_host.receive_json()
        with client.websocket_connect(f'/ws/rooms/{room_id}?name=SecondUser') as ws_second:
            ws_host.receive_json()
            state_second = ws_second.receive_json()
            second_id = state_second['self_peer_id']

            ws_host.close()
            left_msg = ws_second.receive_json()
            assert left_msg['type'] == 'peer_left'
            assert left_msg['new_host_peer_id'] == second_id
