from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, field_validator

from app.models.signaling import IceCandidatePayload, SdpPayload

RoomVisibility = Literal['public', 'private']


class CreateRoomRequest(BaseModel):
    """Payload to create a topic-based group video room (2-4 participants)."""

    topic: str = Field(min_length=2, max_length=48)
    tags: list[str] = Field(default_factory=list)
    max_participants: int = Field(default=4, ge=2, le=4)
    visibility: RoomVisibility = 'public'

    @field_validator('topic')
    @classmethod
    def clean_topic(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError('Room topic must be at least 2 characters.')
        return cleaned

    @field_validator('tags')
    @classmethod
    def normalize_tags(cls, tags: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw_tag in tags:
            cleaned = raw_tag.strip().lower().replace(',', '')[:24]
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
            if len(normalized) >= 3:
                break
        return normalized


class ParticipantSummary(BaseModel):
    """Public participant metadata inside a topic room."""

    peer_id: str
    name: str
    initials: str
    host: bool = False
    muted: bool = False
    cam_on: bool = True
    hand_raised: bool = False
    screen_sharing: bool = False


class RoomSummary(BaseModel):
    """Topic room metadata and current occupancy."""

    id: str
    topic: str
    tags: list[str]
    max_participants: int
    visibility: RoomVisibility
    participant_count: int
    participants: list[ParticipantSummary]


class RoomListResponse(BaseModel):
    """List of active public topic rooms."""

    rooms: list[RoomSummary]


class RoomOfferMessage(BaseModel):
    type: Literal['offer']
    to_peer_id: str = Field(min_length=1)
    description: SdpPayload


class RoomAnswerMessage(BaseModel):
    type: Literal['answer']
    to_peer_id: str = Field(min_length=1)
    description: SdpPayload


class RoomIceCandidateMessage(BaseModel):
    type: Literal['ice_candidate']
    to_peer_id: str = Field(min_length=1)
    candidate: IceCandidatePayload


class RoomChatMessage(BaseModel):
    type: Literal['chat']
    text: str = Field(min_length=1, max_length=1000)

    @field_validator('text')
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError('Chat message cannot be blank.')
        return cleaned


class RoomMediaStateMessage(BaseModel):
    type: Literal['media_state']
    muted: bool
    cam_on: bool
    hand_raised: bool
    screen_sharing: bool


RoomClientMessage = Annotated[
    RoomOfferMessage
    | RoomAnswerMessage
    | RoomIceCandidateMessage
    | RoomChatMessage
    | RoomMediaStateMessage,
    Field(discriminator='type'),
]

_room_client_adapter: TypeAdapter[RoomClientMessage] = TypeAdapter(RoomClientMessage)


def parse_room_client_message(raw_payload: object) -> RoomClientMessage:
    """Validate and parse an incoming room WebSocket JSON payload."""
    return _room_client_adapter.validate_python(raw_payload)


class RoomStateMessage(BaseModel):
    type: Literal['room_state'] = 'room_state'
    self_peer_id: str
    room: RoomSummary
    peers: list[ParticipantSummary]


class RoomPeerJoinedMessage(BaseModel):
    type: Literal['peer_joined'] = 'peer_joined'
    peer: ParticipantSummary
    participant_count: int


class RoomPeerLeftMessage(BaseModel):
    type: Literal['peer_left'] = 'peer_left'
    peer_id: str
    name: str
    participant_count: int
    new_host_peer_id: str | None = None


class RoomPeerStateMessage(BaseModel):
    type: Literal['peer_state'] = 'peer_state'
    peer_id: str
    muted: bool
    cam_on: bool
    hand_raised: bool
    screen_sharing: bool


class RoomRelayedOfferMessage(BaseModel):
    type: Literal['offer'] = 'offer'
    from_peer_id: str
    description: SdpPayload


class RoomRelayedAnswerMessage(BaseModel):
    type: Literal['answer'] = 'answer'
    from_peer_id: str
    description: SdpPayload


class RoomRelayedIceMessage(BaseModel):
    type: Literal['ice_candidate'] = 'ice_candidate'
    from_peer_id: str
    candidate: IceCandidatePayload


class RoomRelayedChatMessage(BaseModel):
    type: Literal['chat'] = 'chat'
    from_peer_id: str
    sender_name: str
    text: str


class RoomErrorMessage(BaseModel):
    type: Literal['error'] = 'error'
    detail: str


RoomServerMessage = (
    RoomStateMessage
    | RoomPeerJoinedMessage
    | RoomPeerLeftMessage
    | RoomPeerStateMessage
    | RoomRelayedOfferMessage
    | RoomRelayedAnswerMessage
    | RoomRelayedIceMessage
    | RoomRelayedChatMessage
    | RoomErrorMessage
)
