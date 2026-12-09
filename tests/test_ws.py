from fastapi.testclient import TestClient

from app.main import create_app


def recv_event(ws: object) -> dict[str, object]:
    """Read next non-presence WebSocket JSON frame."""
    while True:
        payload = ws.receive_json()  # type: ignore[attr-defined]
        if payload.get('type') != 'presence':
            return payload


def test_two_peers_match_and_exchange_signaling_and_chat() -> None:
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect('/ws') as ws_a:
        assert ws_a.receive_json() == {'type': 'presence', 'online_count': 1, 'waiting_count': 0}

        with client.websocket_connect('/ws') as ws_b:
            assert ws_a.receive_json() == {'type': 'presence', 'online_count': 2, 'waiting_count': 0}
            assert ws_b.receive_json() == {'type': 'presence', 'online_count': 2, 'waiting_count': 0}

            stats_res = client.get('/api/stats')
            assert stats_res.status_code == 200
            assert stats_res.json() == {'online_count': 2, 'waiting_count': 0}

            ws_a.send_json({'type': 'join', 'interests': ['Tech', 'WebRTC']})
            assert recv_event(ws_a) == {'type': 'searching'}

            ws_b.send_json({'type': 'join', 'interests': ['webrtc']})
            match_a = recv_event(ws_a)
            match_b = recv_event(ws_b)

            assert match_a['type'] == 'matched'
            assert match_b['type'] == 'matched'
            assert match_a['room_id'] == match_b['room_id']
            assert match_a['shared_interests'] == ['webrtc']
            assert match_b['shared_interests'] == ['webrtc']
            assert match_a['initiator'] != match_b['initiator']

            initiator_ws, responder_ws = (ws_a, ws_b) if match_a['initiator'] else (ws_b, ws_a)

            offer_desc = {'type': 'offer', 'sdp': 'v=0\r\no=- 1 2 IN IP4 127.0.0.1'}
            initiator_ws.send_json({'type': 'offer', 'description': offer_desc})
            assert recv_event(responder_ws) == {'type': 'offer', 'description': offer_desc}

            answer_desc = {'type': 'answer', 'sdp': 'v=0\r\no=- 3 4 IN IP4 127.0.0.1'}
            responder_ws.send_json({'type': 'answer', 'description': answer_desc})
            assert recv_event(initiator_ws) == {'type': 'answer', 'description': answer_desc}

            candidate = {
                'candidate': 'candidate:1 1 udp 123 192.168.1.5 50000 typ host',
                'sdpMid': '0',
            }
            initiator_ws.send_json({'type': 'ice_candidate', 'candidate': candidate})
            relayed_ice = recv_event(responder_ws)
            assert relayed_ice['type'] == 'ice_candidate'
            assert relayed_ice['candidate']['candidate'] == candidate['candidate']

            responder_ws.send_json({'type': 'chat', 'text': 'Hey there!'})
            assert recv_event(initiator_ws) == {'type': 'chat', 'text': 'Hey there!'}


def test_next_and_disconnect_notify_paired_peer() -> None:
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect('/ws') as ws_b:
        with client.websocket_connect('/ws') as ws_a:
            ws_a.send_json({'type': 'join', 'interests': []})
            assert recv_event(ws_a) == {'type': 'searching'}

            ws_b.send_json({'type': 'join', 'interests': []})
            assert recv_event(ws_a)['type'] == 'matched'
            assert recv_event(ws_b)['type'] == 'matched'

            ws_a.send_json({'type': 'next'})
            assert recv_event(ws_b) == {'type': 'peer_left', 'reason': 'skipped'}
            assert recv_event(ws_a) == {'type': 'searching'}

            # Re-pair and test abrupt disconnect when ws_a exits context
            ws_b.send_json({'type': 'join', 'interests': []})
            assert recv_event(ws_a)['type'] == 'matched'
            assert recv_event(ws_b)['type'] == 'matched'

        assert recv_event(ws_b) == {'type': 'peer_left', 'reason': 'disconnected'}

    assert app.state.matchmaking.active_peer_count == 0
    assert app.state.matchmaking.waiting_count == 0


def test_invalid_json_and_unknown_message_return_error_without_closing() -> None:
    client = TestClient(create_app())

    with client.websocket_connect('/ws') as ws:
        ws.send_text('not-valid-json')
        err_json = recv_event(ws)
        assert err_json == {'type': 'error', 'detail': 'Invalid JSON payload.'}

        ws.send_json({'type': 'unsupported_action'})
        err_schema = recv_event(ws)
        assert err_schema == {'type': 'error', 'detail': 'Invalid signaling message.'}

        ws.send_json({'type': 'join', 'interests': ['python']})
        assert recv_event(ws) == {'type': 'searching'}
