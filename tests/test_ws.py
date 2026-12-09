from fastapi.testclient import TestClient

from app.main import create_app


def test_two_peers_match_and_exchange_signaling_and_chat() -> None:
    client = TestClient(create_app())

    with client.websocket_connect('/ws') as ws_a, client.websocket_connect('/ws') as ws_b:
        ws_a.send_json({'type': 'join', 'interests': ['Tech', 'WebRTC']})
        assert ws_a.receive_json() == {'type': 'searching'}

        ws_b.send_json({'type': 'join', 'interests': ['webrtc']})
        match_a = ws_a.receive_json()
        match_b = ws_b.receive_json()

        assert match_a['type'] == 'matched'
        assert match_b['type'] == 'matched'
        assert match_a['room_id'] == match_b['room_id']
        assert match_a['shared_interests'] == ['webrtc']
        assert match_b['shared_interests'] == ['webrtc']
        assert match_a['initiator'] != match_b['initiator']

        initiator_ws, responder_ws = (ws_a, ws_b) if match_a['initiator'] else (ws_b, ws_a)

        offer_desc = {'type': 'offer', 'sdp': 'v=0\r\no=- 1 2 IN IP4 127.0.0.1'}
        initiator_ws.send_json({'type': 'offer', 'description': offer_desc})
        assert responder_ws.receive_json() == {'type': 'offer', 'description': offer_desc}

        answer_desc = {'type': 'answer', 'sdp': 'v=0\r\no=- 3 4 IN IP4 127.0.0.1'}
        responder_ws.send_json({'type': 'answer', 'description': answer_desc})
        assert initiator_ws.receive_json() == {'type': 'answer', 'description': answer_desc}

        candidate = {'candidate': 'candidate:1 1 udp 123 192.168.1.5 50000 typ host', 'sdpMid': '0'}
        initiator_ws.send_json({'type': 'ice_candidate', 'candidate': candidate})
        relayed_ice = responder_ws.receive_json()
        assert relayed_ice['type'] == 'ice_candidate'
        assert relayed_ice['candidate']['candidate'] == candidate['candidate']

        responder_ws.send_json({'type': 'chat', 'text': 'Hey there!'})
        assert initiator_ws.receive_json() == {'type': 'chat', 'text': 'Hey there!'}


def test_next_and_disconnect_notify_paired_peer() -> None:
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect('/ws') as ws_b:
        with client.websocket_connect('/ws') as ws_a:
            ws_a.send_json({'type': 'join', 'interests': []})
            assert ws_a.receive_json() == {'type': 'searching'}

            ws_b.send_json({'type': 'join', 'interests': []})
            assert ws_a.receive_json()['type'] == 'matched'
            assert ws_b.receive_json()['type'] == 'matched'

            ws_a.send_json({'type': 'next'})
            assert ws_b.receive_json() == {'type': 'peer_left', 'reason': 'skipped'}
            assert ws_a.receive_json() == {'type': 'searching'}

            # Re-pair and test abrupt disconnect when ws_a exits context
            ws_b.send_json({'type': 'join', 'interests': []})
            assert ws_a.receive_json()['type'] == 'matched'
            assert ws_b.receive_json()['type'] == 'matched'

        assert ws_b.receive_json() == {'type': 'peer_left', 'reason': 'disconnected'}

    assert app.state.matchmaking.active_peer_count == 0
    assert app.state.matchmaking.waiting_count == 0


def test_invalid_json_and_unknown_message_return_error_without_closing() -> None:
    client = TestClient(create_app())

    with client.websocket_connect('/ws') as ws:
        ws.send_text('not-valid-json')
        err_json = ws.receive_json()
        assert err_json == {'type': 'error', 'detail': 'Invalid JSON payload.'}

        ws.send_json({'type': 'unsupported_action'})
        err_schema = ws.receive_json()
        assert err_schema == {'type': 'error', 'detail': 'Invalid signaling message.'}

        ws.send_json({'type': 'join', 'interests': ['python']})
        assert ws.receive_json() == {'type': 'searching'}
