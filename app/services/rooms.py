import asyncio
from dataclasses import dataclass, field
import time
from uuid import uuid4

from app.models.rooms import (
    CreateRoomRequest,
    ParticipantSummary,
    RoomErrorMessage,
    RoomPeerJoinedMessage,
    RoomPeerLeftMessage,
    RoomPeerStateMessage,
    RoomRelayedChatMessage,
    RoomServerMessage,
    RoomStateMessage,
    RoomSummary,
    RoomVisibility,
)
from app.services.matchmaking import SignalingSocket

_ABANDONED_ROOM_TTL_SECONDS = 600.0


def _compute_initials(name: str) -> str:
    parts = [part for part in name.strip().split() if part]
    if len(parts) >= 2:
        return f'{parts[0][0]}{parts[1][0]}'.upper()
    if len(parts) == 1:
        return parts[0][:2].upper()
    return 'GU'


@dataclass(slots=True)
class RoomPeer:
    peer_id: str
    name: str
    initials: str
    socket: SignalingSocket
    host: bool = False
    muted: bool = False
    cam_on: bool = True
    hand_raised: bool = False
    screen_sharing: bool = False

    def to_summary(self) -> ParticipantSummary:
        return ParticipantSummary(
            peer_id=self.peer_id,
            name=self.name,
            initials=self.initials,
            host=self.host,
            muted=self.muted,
            cam_on=self.cam_on,
            hand_raised=self.hand_raised,
            screen_sharing=self.screen_sharing,
        )


@dataclass(slots=True)
class TopicRoom:
    id: str
    topic: str
    tags: list[str]
    max_participants: int
    visibility: RoomVisibility
    created_at: float = field(default_factory=time.monotonic)
    has_had_participants: bool = False
    peers: dict[str, RoomPeer] = field(default_factory=dict)

    def to_summary(self) -> RoomSummary:
        return RoomSummary(
            id=self.id,
            topic=self.topic,
            tags=list(self.tags),
            max_participants=self.max_participants,
            visibility=self.visibility,
            participant_count=len(self.peers),
            participants=[peer.to_summary() for peer in self.peers.values()],
        )


class RoomManager:
    """In-memory manager for topic-based multi-peer WebRTC rooms (max 4 participants)."""

    def __init__(self) -> None:
        self._rooms: dict[str, TopicRoom] = {}
        self._lock = asyncio.Lock()

    async def create_room(self, payload: CreateRoomRequest) -> RoomSummary:
        room_id = f'rm-{uuid4().hex[:6]}'
        room = TopicRoom(
            id=room_id,
            topic=payload.topic,
            tags=list(payload.tags),
            max_participants=payload.max_participants,
            visibility=payload.visibility,
        )
        async with self._lock:
            self._prune_abandoned_locked()
            self._rooms[room_id] = room
            return room.to_summary()

    async def list_public_rooms(self) -> list[RoomSummary]:
        async with self._lock:
            self._prune_abandoned_locked()
            return [
                room.to_summary()
                for room in reversed(list(self._rooms.values()))
                if room.visibility == 'public'
            ]

    async def get_room(self, room_id: str) -> RoomSummary | None:
        async with self._lock:
            self._prune_abandoned_locked()
            room = self._rooms.get(room_id)
            return room.to_summary() if room is not None else None

    async def join_room(
        self, room_id: str, socket: SignalingSocket, display_name: str | None = None
    ) -> tuple[ParticipantSummary | None, str | None]:
        notifications: list[tuple[SignalingSocket, RoomServerMessage]] = []
        joined_summary: ParticipantSummary | None = None

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return None, 'Room not found.'
            if len(room.peers) >= room.max_participants:
                return None, 'Room is full.'

            peer_id = uuid4().hex
            clean_name = (display_name or '').strip()[:24] or f'Guest {len(room.peers) + 1}'
            is_host = len(room.peers) == 0
            existing_summaries = [peer.to_summary() for peer in room.peers.values()]

            peer = RoomPeer(
                peer_id=peer_id,
                name=clean_name,
                initials=_compute_initials(clean_name),
                socket=socket,
                host=is_host,
            )
            room.peers[peer_id] = peer
            room.has_had_participants = True
            joined_summary = peer.to_summary()

            notifications.append(
                (
                    socket,
                    RoomStateMessage(
                        self_peer_id=peer_id,
                        room=room.to_summary(),
                        peers=existing_summaries,
                    ),
                )
            )

            join_notice = RoomPeerJoinedMessage(
                peer=joined_summary,
                participant_count=len(room.peers),
            )
            for existing in room.peers.values():
                if existing.peer_id != peer_id:
                    notifications.append((existing.socket, join_notice))

        await self._dispatch(notifications)
        return joined_summary, None

    async def leave_room(self, room_id: str, peer_id: str) -> None:
        notifications: list[tuple[SignalingSocket, RoomServerMessage]] = []

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return
            peer = room.peers.pop(peer_id, None)
            if peer is None:
                return

            if len(room.peers) == 0:
                if room.has_had_participants:
                    self._rooms.pop(room_id, None)
                return

            new_host_peer_id: str | None = None
            if peer.host:
                next_peer = next(iter(room.peers.values()))
                next_peer.host = True
                new_host_peer_id = next_peer.peer_id

            left_notice = RoomPeerLeftMessage(
                peer_id=peer.peer_id,
                name=peer.name,
                participant_count=len(room.peers),
                new_host_peer_id=new_host_peer_id,
            )
            for remaining in room.peers.values():
                notifications.append((remaining.socket, left_notice))

        await self._dispatch(notifications)

    async def relay_to_peer(
        self, room_id: str, sender_id: str, target_id: str, message: RoomServerMessage
    ) -> bool:
        target_socket: SignalingSocket | None = None
        sender_socket: SignalingSocket | None = None

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False
            sender = room.peers.get(sender_id)
            if sender is None:
                return False
            sender_socket = sender.socket
            target = room.peers.get(target_id)
            if target is not None and target.peer_id != sender_id:
                target_socket = target.socket

        if target_socket is None:
            if sender_socket is not None:
                await self._dispatch(
                    [(sender_socket, RoomErrorMessage(detail='Target peer is not in the room.'))]
                )
            return False

        await self._dispatch([(target_socket, message)])
        return True

    async def update_media_state(
        self,
        room_id: str,
        peer_id: str,
        muted: bool,
        cam_on: bool,
        hand_raised: bool,
        screen_sharing: bool,
    ) -> None:
        notifications: list[tuple[SignalingSocket, RoomServerMessage]] = []

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return
            peer = room.peers.get(peer_id)
            if peer is None:
                return
            peer.muted = muted
            peer.cam_on = cam_on
            peer.hand_raised = hand_raised
            peer.screen_sharing = screen_sharing

            state_msg = RoomPeerStateMessage(
                peer_id=peer_id,
                muted=muted,
                cam_on=cam_on,
                hand_raised=hand_raised,
                screen_sharing=screen_sharing,
            )
            for member in room.peers.values():
                if member.peer_id != peer_id:
                    notifications.append((member.socket, state_msg))

        await self._dispatch(notifications)

    async def broadcast_chat(self, room_id: str, sender_id: str, text: str) -> None:
        notifications: list[tuple[SignalingSocket, RoomServerMessage]] = []

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return
            sender = room.peers.get(sender_id)
            if sender is None:
                return

            chat_msg = RoomRelayedChatMessage(
                from_peer_id=sender_id,
                sender_name=sender.name,
                text=text,
            )
            for member in room.peers.values():
                if member.peer_id != sender_id:
                    notifications.append((member.socket, chat_msg))

        await self._dispatch(notifications)

    def _prune_abandoned_locked(self) -> None:
        now = time.monotonic()
        expired = [
            room_id
            for room_id, room in self._rooms.items()
            if len(room.peers) == 0
            and not room.has_had_participants
            and (now - room.created_at) > _ABANDONED_ROOM_TTL_SECONDS
        ]
        for room_id in expired:
            self._rooms.pop(room_id, None)

    async def _dispatch(
        self, notifications: list[tuple[SignalingSocket, RoomServerMessage]]
    ) -> None:
        for socket, message in notifications:
            try:
                await socket.send_json(message.model_dump())
            except Exception:
                continue
