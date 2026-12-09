import asyncio

from app.models.signaling import RelayedChatMessage
from app.services.matchmaking import MatchmakingManager


class FakeSocket:
    """In-memory SignalingSocket stub capturing sent server messages."""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send_json(self, data: object) -> None:
        assert isinstance(data, dict)
        self.sent.append(data)

    def events(self) -> list[dict[str, object]]:
        return [msg for msg in self.sent if msg['type'] != 'presence']


def test_fifo_matchmaking_pairs_two_peers_with_one_initiator() -> None:
    async def scenario() -> None:
        manager = MatchmakingManager()
        sock_a = FakeSocket()
        sock_b = FakeSocket()

        peer_a = await manager.register(sock_a)
        assert sock_a.sent[-1] == {'type': 'presence', 'online_count': 1, 'waiting_count': 0}

        peer_b = await manager.register(sock_b)
        assert sock_a.sent[-1] == {'type': 'presence', 'online_count': 2, 'waiting_count': 0}

        await manager.join_queue(peer_a.peer_id)
        assert sock_a.events() == [{'type': 'searching'}]
        assert sock_a.sent[-1] == {'type': 'presence', 'online_count': 2, 'waiting_count': 1}
        assert manager.waiting_count == 1

        await manager.join_queue(peer_b.peer_id)
        assert manager.waiting_count == 0
        assert sock_a.sent[-1] == {'type': 'presence', 'online_count': 2, 'waiting_count': 0}
        assert sock_a.events()[-1]['type'] == 'matched'
        assert sock_b.events()[-1]['type'] == 'matched'
        assert sock_a.events()[-1]['room_id'] == sock_b.events()[-1]['room_id']
        assert sock_a.events()[-1]['initiator'] != sock_b.events()[-1]['initiator']

    asyncio.run(scenario())


def test_fallback_pairs_peers_when_tags_do_not_overlap() -> None:
    async def scenario() -> None:
        manager = MatchmakingManager()
        sock_music = FakeSocket()
        sock_gaming = FakeSocket()

        p_music = await manager.register(sock_music)
        p_gaming = await manager.register(sock_gaming)

        await manager.join_queue(p_music.peer_id, ['music', 'movies'])
        await manager.join_queue(p_gaming.peer_id, ['gaming'])

        assert sock_music.events()[-1]['type'] == 'matched'
        assert sock_gaming.events()[-1]['type'] == 'matched'
        assert sock_music.events()[-1]['shared_interests'] == []
        assert sock_gaming.events()[-1]['shared_interests'] == []

    asyncio.run(scenario())


def test_next_peer_skips_current_and_matches_shared_interest() -> None:
    async def scenario() -> None:
        manager = MatchmakingManager()
        sock_a = FakeSocket()
        sock_b = FakeSocket()
        sock_c = FakeSocket()

        p_a = await manager.register(sock_a)
        p_b = await manager.register(sock_b)
        p_c = await manager.register(sock_c)

        await manager.join_queue(p_a.peer_id, ['coding', 'music'])
        await manager.join_queue(p_b.peer_id, ['music'])
        assert sock_a.events()[-1]['shared_interests'] == ['music']

        # Third peer joins and waits in queue
        await manager.join_queue(p_c.peer_id, ['coding'])
        assert sock_c.events() == [{'type': 'searching'}]

        # Peer A clicks Next -> B is notified 'skipped', A pairs with waiting C
        await manager.next_peer(p_a.peer_id)
        assert sock_b.events()[-1] == {'type': 'peer_left', 'reason': 'skipped'}
        assert sock_a.events()[-1]['type'] == 'matched'
        assert sock_a.events()[-1]['shared_interests'] == ['coding']
        assert sock_c.events()[-1]['type'] == 'matched'
        assert sock_c.events()[-1]['shared_interests'] == ['coding']

    asyncio.run(scenario())


def test_leave_exits_call_while_keeping_peer_registered() -> None:
    async def scenario() -> None:
        manager = MatchmakingManager()
        sock_a = FakeSocket()
        sock_b = FakeSocket()

        p_a = await manager.register(sock_a)
        p_b = await manager.register(sock_b)

        await manager.join_queue(p_a.peer_id)
        await manager.join_queue(p_b.peer_id)
        await manager.leave(p_a.peer_id)

        assert sock_b.events()[-1] == {'type': 'peer_left', 'reason': 'disconnected'}
        assert manager.active_peer_count == 2
        assert manager.waiting_count == 0

        # Peer A can re-join queue on the same socket
        await manager.join_queue(p_a.peer_id, ['tech'])
        assert sock_a.events()[-1] == {'type': 'searching'}
        assert manager.waiting_count == 1

    asyncio.run(scenario())


def test_relay_chat_and_disconnect_notification() -> None:
    async def scenario() -> None:
        manager = MatchmakingManager()
        sock_a = FakeSocket()
        sock_b = FakeSocket()

        p_a = await manager.register(sock_a)
        p_b = await manager.register(sock_b)

        # Unpaired relay emits error back to sender
        relayed_early = await manager.relay_to_partner(
            p_a.peer_id, RelayedChatMessage(text='hi?')
        )
        assert relayed_early is False
        assert sock_a.events()[-1] == {'type': 'error', 'detail': 'No active peer connection.'}

        # Pair and relay
        await manager.join_queue(p_a.peer_id)
        await manager.join_queue(p_b.peer_id)
        relayed = await manager.relay_to_partner(
            p_a.peer_id, RelayedChatMessage(text='hello peer!')
        )
        assert relayed is True
        assert sock_b.events()[-1] == {'type': 'chat', 'text': 'hello peer!'}

        # Disconnect notifies partner and removes disconnected peer
        await manager.disconnect(p_a.peer_id)
        assert sock_b.events()[-1] == {'type': 'peer_left', 'reason': 'disconnected'}
        assert sock_b.sent[-1] == {'type': 'presence', 'online_count': 1, 'waiting_count': 0}
        assert manager.active_peer_count == 1

    asyncio.run(scenario())
