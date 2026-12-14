import asyncio
from dataclasses import dataclass, field
import random
import time
from uuid import uuid4

from app.models.jam import (
    CreateJamRequest,
    JamPeerJoinedMessage,
    JamPeerLeftMessage,
    JamPeerSummary,
    JamPlaybackSnapshot,
    JamReactBroadcastMessage,
    JamServerMessage,
    JamStateMessage,
    JamSummaryResponse,
    JamSyncBroadcastMessage,
    JamSyncUpdateMessage,
    JamVoiceStateBroadcastMessage,
    JamWhisperBroadcastMessage,
)
from app.services.matchmaking import SignalingSocket
from app.services.rooms import _compute_initials

_CODE_WORDS = ('MOON', 'LUNA', 'NEON', 'DUSK', 'NOVA', 'HAZE', 'ECHO', 'VELV')
_ABANDONED_JAM_TTL_SECONDS = 600.0
_MAX_DUO_PEERS = 2


@dataclass(slots=True)
class JamPeer:
    peer_id: str
    name: str
    initials: str
    socket: SignalingSocket
    host: bool = False
    mic_on: bool = False
    speaking: bool = False

    def to_summary(self) -> JamPeerSummary:
        return JamPeerSummary(
            peer_id=self.peer_id,
            name=self.name,
            initials=self.initials,
            host=self.host,
            mic_on=self.mic_on,
            speaking=self.speaking,
        )


@dataclass(slots=True)
class DuoJamSession:
    code: str
    playback: JamPlaybackSnapshot
    created_at: float = field(default_factory=time.monotonic)
    has_had_participants: bool = False
    peers: dict[str, JamPeer] = field(default_factory=dict)

    def current_playback_snapshot(self, now_epoch: float | None = None) -> JamPlaybackSnapshot:
        """Compute live extrapolated track position if currently playing."""
        now = time.time() if now_epoch is None else now_epoch
        snap = self.playback.model_copy()
        if snap.playing and snap.updated_at > 0:
            elapsed = max(0.0, now - snap.updated_at) * snap.playback_rate
            live_pos = snap.position_seconds + elapsed
            if snap.track and snap.track.duration_seconds > 0:
                live_pos = min(float(snap.track.duration_seconds), live_pos)
            snap.position_seconds = round(live_pos, 3)
            snap.updated_at = now
        return snap

    def to_summary(self) -> JamSummaryResponse:
        return JamSummaryResponse(
            code=self.code,
            participant_count=len(self.peers),
            max_participants=_MAX_DUO_PEERS,
            peers=[peer.to_summary() for peer in self.peers.values()],
            playback=self.current_playback_snapshot(),
        )


class JamManager:
    """In-memory 2-seat After Hours Duo co-listen & voice signaling manager."""

    def __init__(self) -> None:
        self._jams: dict[str, DuoJamSession] = {}
        self._lock = asyncio.Lock()

    async def create_jam(self, payload: CreateJamRequest) -> JamSummaryResponse:
        now_epoch = time.time()
        playback = JamPlaybackSnapshot(
            track=payload.track,
            mood=payload.mood.strip() or 'night',
            playing=payload.playing,
            position_seconds=payload.position_seconds,
            playback_rate=payload.playback_rate,
            updated_at=now_epoch,
            updated_by=(payload.host_name or 'Host').strip() or 'Host',
        )
        async with self._lock:
            self._prune_abandoned_locked()
            code = self._allocate_code_locked()
            session = DuoJamSession(code=code, playback=playback)
            self._jams[code] = session
            return session.to_summary()

    async def get_jam(self, code: str) -> JamSummaryResponse | None:
        normalized = code.strip().upper()
        async with self._lock:
            self._prune_abandoned_locked()
            session = self._jams.get(normalized)
            return session.to_summary() if session is not None else None

    async def join_jam(
        self, code: str, socket: SignalingSocket, display_name: str | None = None
    ) -> tuple[JamPeerSummary | None, str | None]:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []
        peer_summary: JamPeerSummary | None = None

        async with self._lock:
            self._prune_abandoned_locked()
            session = self._jams.get(normalized)
            if session is None:
                return None, 'Duo session not found.'
            if len(session.peers) >= _MAX_DUO_PEERS:
                return None, 'Duo session is full.'

            peer_id = uuid4().hex[:10]
            clean_name = (display_name or '').strip()[:24] or f'Listener {len(session.peers) + 1}'
            is_host = not session.peers
            peer = JamPeer(
                peer_id=peer_id,
                name=clean_name,
                initials=_compute_initials(clean_name),
                socket=socket,
                host=is_host,
            )
            existing = list(session.peers.values())
            session.peers[peer_id] = peer
            session.has_had_participants = True
            peer_summary = peer.to_summary()
            now_epoch = time.time()

            for other in existing:
                deliveries.append(
                    (
                        other.socket,
                        JamPeerJoinedMessage(
                            peer=peer_summary,
                            participant_count=len(session.peers),
                        ),
                    )
                )

            deliveries.append(
                (
                    socket,
                    JamStateMessage(
                        code=session.code,
                        self_peer_id=peer_id,
                        peers=[p.to_summary() for p in existing],
                        playback=session.current_playback_snapshot(now_epoch),
                        server_time=now_epoch,
                    ),
                )
            )

        await self._send_many(deliveries)
        return peer_summary, None

    async def leave_jam(self, code: str, peer_id: str) -> None:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []

        async with self._lock:
            session = self._jams.get(normalized)
            if session is None:
                return
            removed = session.peers.pop(peer_id, None)
            if removed is None:
                return
            if not session.peers:
                self._jams.pop(normalized, None)
                return
            count = len(session.peers)
            for other in session.peers.values():
                deliveries.append(
                    (
                        other.socket,
                        JamPeerLeftMessage(peer_id=peer_id, participant_count=count),
                    )
                )

        await self._send_many(deliveries)

    async def apply_sync_update(
        self, code: str, peer_id: str, update: JamSyncUpdateMessage
    ) -> None:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []

        async with self._lock:
            session = self._jams.get(normalized)
            if session is None:
                return
            sender = session.peers.get(peer_id)
            if sender is None:
                return

            now_epoch = time.time()
            next_track = update.track if update.track is not None else session.playback.track
            next_mood = update.mood if update.mood is not None else session.playback.mood
            snapshot = JamPlaybackSnapshot(
                track=next_track,
                mood=next_mood,
                playing=update.playing,
                position_seconds=update.position_seconds,
                playback_rate=update.playback_rate,
                updated_at=now_epoch,
                updated_by=sender.name,
            )
            session.playback = snapshot

            for other in session.peers.values():
                if other.peer_id == peer_id:
                    continue
                deliveries.append(
                    (
                        other.socket,
                        JamSyncBroadcastMessage(
                            playback=snapshot,
                            from_peer_id=peer_id,
                            from_name=sender.name,
                            action_label=update.action_label,
                            server_time=now_epoch,
                        ),
                    )
                )

        await self._send_many(deliveries)

    async def broadcast_whisper(self, code: str, peer_id: str, text: str) -> None:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []

        async with self._lock:
            session = self._jams.get(normalized)
            if session is None or peer_id not in session.peers:
                return
            sender = session.peers[peer_id]
            for other in session.peers.values():
                if other.peer_id == peer_id:
                    continue
                deliveries.append(
                    (
                        other.socket,
                        JamWhisperBroadcastMessage(
                            from_peer_id=peer_id,
                            sender_name=sender.name,
                            text=text,
                        ),
                    )
                )

        await self._send_many(deliveries)

    async def broadcast_react(self, code: str, peer_id: str, emoji: str) -> None:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []

        async with self._lock:
            session = self._jams.get(normalized)
            if session is None or peer_id not in session.peers:
                return
            sender = session.peers[peer_id]
            for other in session.peers.values():
                if other.peer_id == peer_id:
                    continue
                deliveries.append(
                    (
                        other.socket,
                        JamReactBroadcastMessage(
                            from_peer_id=peer_id,
                            sender_name=sender.name,
                            emoji=emoji,
                        ),
                    )
                )

        await self._send_many(deliveries)

    async def update_voice_state(
        self, code: str, peer_id: str, mic_on: bool, speaking: bool
    ) -> None:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []

        async with self._lock:
            session = self._jams.get(normalized)
            if session is None or peer_id not in session.peers:
                return
            peer = session.peers[peer_id]
            peer.mic_on = mic_on
            peer.speaking = speaking if mic_on else False
            for other in session.peers.values():
                if other.peer_id == peer_id:
                    continue
                deliveries.append(
                    (
                        other.socket,
                        JamVoiceStateBroadcastMessage(
                            peer_id=peer_id,
                            mic_on=peer.mic_on,
                            speaking=peer.speaking,
                        ),
                    )
                )

        await self._send_many(deliveries)

    async def relay_rtc_to_partner(
        self, code: str, sender_id: str, message: JamServerMessage
    ) -> None:
        normalized = code.strip().upper()
        deliveries: list[tuple[SignalingSocket, JamServerMessage]] = []

        async with self._lock:
            session = self._jams.get(normalized)
            if session is None or sender_id not in session.peers:
                return
            for other in session.peers.values():
                if other.peer_id != sender_id:
                    deliveries.append((other.socket, message))

        await self._send_many(deliveries)

    def _allocate_code_locked(self) -> str:
        for _ in range(32):
            candidate = f'{random.choice(_CODE_WORDS)}-{random.randint(10, 99)}'
            if candidate not in self._jams:
                return candidate
        return f'VIBE-{uuid4().hex[:4].upper()}'

    def _prune_abandoned_locked(self) -> None:
        now = time.monotonic()
        stale = [
            code
            for code, session in self._jams.items()
            if not session.peers
            and not session.has_had_participants
            and (now - session.created_at) >= _ABANDONED_JAM_TTL_SECONDS
        ]
        for code in stale:
            del self._jams[code]

    async def _send_many(self, deliveries: list[tuple[SignalingSocket, JamServerMessage]]) -> None:
        for socket, message in deliveries:
            try:
                await socket.send_json(message.model_dump())
            except Exception:
                pass
