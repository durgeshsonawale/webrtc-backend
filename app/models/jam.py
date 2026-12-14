from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, field_validator

from app.models.music import MusicTrack
from app.models.signaling import IceCandidatePayload, SdpPayload


class JamPlaybackSnapshot(BaseModel):
    """Synchronized playback state shared by a 2-seat After Hours session."""

    track: MusicTrack | None = None
    mood: str = 'night'
    playing: bool = False
    position_seconds: float = Field(default=0.0, ge=0.0)
    playback_rate: float = Field(default=1.0, ge=0.5, le=2.0)
    updated_at: float = 0.0
    updated_by: str | None = None


class JamPeerSummary(BaseModel):
    """Participant metadata inside a 2-seat Duo vibe session."""

    peer_id: str
    name: str
    initials: str
    host: bool = False
    mic_on: bool = False
    speaking: bool = False


class CreateJamRequest(BaseModel):
    """Request to open a private 2-seat After Hours co-listen session."""

    mood: str = 'night'
    track: MusicTrack | None = None
    playing: bool = False
    position_seconds: float = Field(default=0.0, ge=0.0)
    playback_rate: float = Field(default=1.0, ge=0.5, le=2.0)
    host_name: str | None = Field(default=None, max_length=24)


class JamSummaryResponse(BaseModel):
    """Metadata returned when creating or inspecting a Duo invite code."""

    code: str
    participant_count: int
    max_participants: int = 2
    peers: list[JamPeerSummary]
    playback: JamPlaybackSnapshot


class JamSyncUpdateMessage(BaseModel):
    """Client playback update broadcast to partner in Shared DJ mode."""

    type: Literal['sync_update']
    track: MusicTrack | None = None
    mood: str | None = None
    playing: bool
    position_seconds: float = Field(default=0.0, ge=0.0)
    playback_rate: float = Field(default=1.0, ge=0.5, le=2.0)
    action_label: str | None = Field(default=None, max_length=48)


class JamWhisperMessage(BaseModel):
    """Short translucent whisper dropped over the shared vinyl stage."""

    type: Literal['whisper']
    text: str = Field(min_length=1, max_length=160)

    @field_validator('text')
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError('Whisper cannot be blank.')
        return cleaned


class JamReactMessage(BaseModel):
    """Floating emoji reaction burst across both screens."""

    type: Literal['react']
    emoji: str = Field(min_length=1, max_length=12)


class JamVoiceStateMessage(BaseModel):
    """Voice mic & speaking status for soft audio ducking."""

    type: Literal['voice_state']
    mic_on: bool
    speaking: bool


class JamOfferMessage(BaseModel):
    type: Literal['offer']
    description: SdpPayload


class JamAnswerMessage(BaseModel):
    type: Literal['answer']
    description: SdpPayload


class JamIceCandidateMessage(BaseModel):
    type: Literal['ice_candidate']
    candidate: IceCandidatePayload


class JamPingMessage(BaseModel):
    type: Literal['ping']
    client_ts: float


JamClientMessage = Annotated[
    JamSyncUpdateMessage
    | JamWhisperMessage
    | JamReactMessage
    | JamVoiceStateMessage
    | JamOfferMessage
    | JamAnswerMessage
    | JamIceCandidateMessage
    | JamPingMessage,
    Field(discriminator='type'),
]

_jam_client_adapter: TypeAdapter[JamClientMessage] = TypeAdapter(JamClientMessage)


def parse_jam_client_message(payload: object) -> JamClientMessage:
    """Validate and parse an incoming WebSocket message for a Duo jam."""
    return _jam_client_adapter.validate_python(payload)


class JamStateMessage(BaseModel):
    type: Literal['jam_state'] = 'jam_state'
    code: str
    self_peer_id: str
    peers: list[JamPeerSummary]
    playback: JamPlaybackSnapshot
    server_time: float


class JamPeerJoinedMessage(BaseModel):
    type: Literal['jam_peer_joined'] = 'jam_peer_joined'
    peer: JamPeerSummary
    participant_count: int


class JamPeerLeftMessage(BaseModel):
    type: Literal['jam_peer_left'] = 'jam_peer_left'
    peer_id: str
    participant_count: int


class JamSyncBroadcastMessage(BaseModel):
    type: Literal['jam_sync'] = 'jam_sync'
    playback: JamPlaybackSnapshot
    from_peer_id: str
    from_name: str
    action_label: str | None = None
    server_time: float


class JamWhisperBroadcastMessage(BaseModel):
    type: Literal['jam_whisper'] = 'jam_whisper'
    from_peer_id: str
    sender_name: str
    text: str


class JamReactBroadcastMessage(BaseModel):
    type: Literal['jam_react'] = 'jam_react'
    from_peer_id: str
    sender_name: str
    emoji: str


class JamVoiceStateBroadcastMessage(BaseModel):
    type: Literal['jam_voice_state'] = 'jam_voice_state'
    peer_id: str
    mic_on: bool
    speaking: bool


class JamRelayedOfferMessage(BaseModel):
    type: Literal['offer'] = 'offer'
    from_peer_id: str
    description: SdpPayload


class JamRelayedAnswerMessage(BaseModel):
    type: Literal['answer'] = 'answer'
    from_peer_id: str
    description: SdpPayload


class JamRelayedIceMessage(BaseModel):
    type: Literal['ice_candidate'] = 'ice_candidate'
    from_peer_id: str
    candidate: IceCandidatePayload


class JamPongMessage(BaseModel):
    type: Literal['pong'] = 'pong'
    client_ts: float
    server_time: float


class JamErrorMessage(BaseModel):
    type: Literal['error'] = 'error'
    detail: str


JamServerMessage = (
    JamStateMessage
    | JamPeerJoinedMessage
    | JamPeerLeftMessage
    | JamSyncBroadcastMessage
    | JamWhisperBroadcastMessage
    | JamReactBroadcastMessage
    | JamVoiceStateBroadcastMessage
    | JamRelayedOfferMessage
    | JamRelayedAnswerMessage
    | JamRelayedIceMessage
    | JamPongMessage
    | JamErrorMessage
)
