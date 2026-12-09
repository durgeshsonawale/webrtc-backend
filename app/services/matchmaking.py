import asyncio
from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4

from app.models.signaling import (
    ErrorMessage,
    MatchedMessage,
    PeerLeftMessage,
    PresenceMessage,
    SearchingMessage,
    ServerMessage,
)


class SignalingSocket(Protocol):
    """Minimal WebSocket interface required by MatchmakingManager."""

    async def send_json(self, data: object) -> None: ...


@dataclass(slots=True)
class PeerSession:
    """In-memory state for a single connected signaling client."""

    peer_id: str
    socket: SignalingSocket
    interests: list[str] = field(default_factory=list)
    partner_id: str | None = None
    room_id: str | None = None
    in_queue: bool = False
    last_partner_id: str | None = None


class MatchmakingManager:
    """Thread/task-safe in-memory matchmaking queue and peer-pair registry."""

    def __init__(self) -> None:
        self._peers: dict[str, PeerSession] = {}
        self._waiting_queue: list[str] = []
        self._lock = asyncio.Lock()

    @property
    def active_peer_count(self) -> int:
        return len(self._peers)

    @property
    def waiting_count(self) -> int:
        return len(self._waiting_queue)

    async def get_stats(self) -> tuple[int, int]:
        """Return (online_count, waiting_count) snapshot."""
        async with self._lock:
            return len(self._peers), len(self._waiting_queue)

    async def register(self, socket: SignalingSocket) -> PeerSession:
        """Register a newly accepted WebSocket client and broadcast updated presence."""
        peer_id = uuid4().hex
        session = PeerSession(peer_id=peer_id, socket=socket)
        notifications: list[tuple[SignalingSocket, ServerMessage]] = []
        async with self._lock:
            self._peers[peer_id] = session
            self._append_presence_broadcast_locked(notifications)
        await self._dispatch(notifications)
        return session

    async def join_queue(self, peer_id: str, interests: list[str] | None = None) -> None:
        """Enter the matchmaking queue and pair immediately if a waiting peer fits."""
        notifications: list[tuple[SignalingSocket, ServerMessage]] = []

        async with self._lock:
            peer = self._peers.get(peer_id)
            if peer is None:
                return

            if interests is not None:
                peer.interests = list(interests)

            self._detach_partner_locked(peer, reason='skipped', notifications=notifications)
            self._remove_from_queue_locked(peer)

            candidate_result = self._find_best_candidate_locked(peer)
            if candidate_result is None:
                self._waiting_queue.append(peer.peer_id)
                peer.in_queue = True
                notifications.append((peer.socket, SearchingMessage()))
            else:
                partner, shared = candidate_result
                self._pair_peers_locked(
                    initiator_peer=peer,
                    responder_peer=partner,
                    shared_interests=shared,
                    notifications=notifications,
                )

            self._append_presence_broadcast_locked(notifications)

        await self._dispatch(notifications)

    async def next_peer(self, peer_id: str) -> None:
        """Leave the current partner and re-enter the matchmaking queue."""
        await self.join_queue(peer_id)

    async def leave(self, peer_id: str) -> None:
        """Exit matchmaking or end the active call while keeping the socket open."""
        notifications: list[tuple[SignalingSocket, ServerMessage]] = []

        async with self._lock:
            peer = self._peers.get(peer_id)
            if peer is None:
                return
            self._remove_from_queue_locked(peer)
            self._detach_partner_locked(peer, reason='disconnected', notifications=notifications)
            self._append_presence_broadcast_locked(notifications)

        await self._dispatch(notifications)

    async def disconnect(self, peer_id: str) -> None:
        """Remove a closed WebSocket peer and notify any paired partner."""
        notifications: list[tuple[SignalingSocket, ServerMessage]] = []

        async with self._lock:
            peer = self._peers.pop(peer_id, None)
            if peer is None:
                return
            self._remove_from_queue_locked(peer)
            self._detach_partner_locked(peer, reason='disconnected', notifications=notifications)
            self._append_presence_broadcast_locked(notifications)

        await self._dispatch(notifications)

    async def relay_to_partner(self, sender_id: str, message: ServerMessage) -> bool:
        """Forward a signaling or chat message to the sender's currently paired peer."""
        target_socket: SignalingSocket | None = None
        sender_socket: SignalingSocket | None = None

        async with self._lock:
            sender = self._peers.get(sender_id)
            if sender is None:
                return False
            sender_socket = sender.socket
            if sender.partner_id:
                partner = self._peers.get(sender.partner_id)
                if partner is not None:
                    target_socket = partner.socket

        if target_socket is None:
            if sender_socket is not None:
                await self._dispatch(
                    [(sender_socket, ErrorMessage(detail='No active peer connection.'))]
                )
            return False

        await self._dispatch([(target_socket, message)])
        return True

    def _find_best_candidate_locked(
        self, peer: PeerSession
    ) -> tuple[PeerSession, list[str]] | None:
        """Pick the best waiting peer: highest shared interest count, then FIFO."""
        peer_tags = set(peer.interests)
        best_candidate: PeerSession | None = None
        best_shared: list[str] = []
        best_score: tuple[int, int, int] = (-1, -1, -1)

        for idx, candidate_id in enumerate(self._waiting_queue):
            if candidate_id == peer.peer_id:
                continue
            candidate = self._peers.get(candidate_id)
            if candidate is None or candidate.partner_id is not None:
                continue

            shared = (
                [tag for tag in peer.interests if tag in candidate.interests]
                if peer_tags
                else []
            )
            not_last_partner = 1 if candidate.peer_id != peer.last_partner_id else 0
            # Higher shared tag count wins; then non-repeat partner; then earlier in queue.
            score = (len(shared), not_last_partner, -idx)
            if score > best_score:
                best_score = score
                best_candidate = candidate
                best_shared = shared

        if best_candidate is None:
            return None
        return best_candidate, best_shared

    def _pair_peers_locked(
        self,
        initiator_peer: PeerSession,
        responder_peer: PeerSession,
        shared_interests: list[str],
        notifications: list[tuple[SignalingSocket, ServerMessage]],
    ) -> None:
        self._remove_from_queue_locked(initiator_peer)
        self._remove_from_queue_locked(responder_peer)

        room_id = uuid4().hex
        initiator_peer.partner_id = responder_peer.peer_id
        responder_peer.partner_id = initiator_peer.peer_id
        initiator_peer.room_id = room_id
        responder_peer.room_id = room_id
        initiator_peer.last_partner_id = responder_peer.peer_id
        responder_peer.last_partner_id = initiator_peer.peer_id

        notifications.append(
            (
                initiator_peer.socket,
                MatchedMessage(
                    room_id=room_id,
                    initiator=True,
                    shared_interests=shared_interests,
                ),
            )
        )
        notifications.append(
            (
                responder_peer.socket,
                MatchedMessage(
                    room_id=room_id,
                    initiator=False,
                    shared_interests=shared_interests,
                ),
            )
        )

    def _detach_partner_locked(
        self,
        peer: PeerSession,
        reason: str,
        notifications: list[tuple[SignalingSocket, ServerMessage]],
    ) -> None:
        if peer.partner_id is None:
            peer.room_id = None
            return

        partner = self._peers.get(peer.partner_id)
        peer.partner_id = None
        peer.room_id = None

        if partner is not None and partner.partner_id == peer.peer_id:
            partner.partner_id = None
            partner.room_id = None
            left_reason = 'skipped' if reason == 'skipped' else 'disconnected'
            notifications.append((partner.socket, PeerLeftMessage(reason=left_reason)))

    def _remove_from_queue_locked(self, peer: PeerSession) -> None:
        peer.in_queue = False
        if peer.peer_id in self._waiting_queue:
            self._waiting_queue.remove(peer.peer_id)

    def _append_presence_broadcast_locked(
        self, notifications: list[tuple[SignalingSocket, ServerMessage]]
    ) -> None:
        presence = PresenceMessage(
            online_count=len(self._peers),
            waiting_count=len(self._waiting_queue),
        )
        for active_peer in self._peers.values():
            notifications.append((active_peer.socket, presence))

    async def _dispatch(self, notifications: list[tuple[SignalingSocket, ServerMessage]]) -> None:
        for socket, message in notifications:
            try:
                await socket.send_json(message.model_dump())
            except Exception:
                # Socket may have closed concurrently; disconnect cleanup handles removal.
                continue
