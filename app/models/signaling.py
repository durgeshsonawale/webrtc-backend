from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, field_validator


class SdpPayload(BaseModel):
    """Session Description Protocol payload matching RTCSessionDescriptionInit."""

    type: Literal['offer', 'answer']
    sdp: str = Field(min_length=1)


class IceCandidatePayload(BaseModel):
    """ICE network candidate payload matching RTCIceCandidateInit."""

    candidate: str
    sdpMid: str | None = None
    sdpMLineIndex: int | None = None
    usernameFragment: str | None = None


class JoinQueueMessage(BaseModel):
    """Client request to enter the matchmaking queue with optional interest tags."""

    type: Literal['join']
    interests: list[str] = Field(default_factory=list)

    @field_validator('interests')
    @classmethod
    def normalize_interests(cls, tags: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw_tag in tags:
            cleaned = raw_tag.strip().lower().replace(',', '')[:24]
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
            if len(normalized) >= 8:
                break
        return normalized


class OfferMessage(BaseModel):
    """Client WebRTC SDP offer to forward to the matched peer."""

    type: Literal['offer']
    description: SdpPayload


class AnswerMessage(BaseModel):
    """Client WebRTC SDP answer to forward to the matched peer."""

    type: Literal['answer']
    description: SdpPayload


class IceCandidateMessage(BaseModel):
    """Client ICE candidate to forward to the matched peer."""

    type: Literal['ice_candidate']
    candidate: IceCandidatePayload


class ChatTextMessage(BaseModel):
    """Client text chat message to relay to the matched peer."""

    type: Literal['chat']
    text: str = Field(min_length=1, max_length=1000)

    @field_validator('text')
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError('Chat message cannot be blank.')
        return cleaned


class NextPeerMessage(BaseModel):
    """Client request to leave the current peer and immediately re-queue."""

    type: Literal['next']


class LeaveQueueMessage(BaseModel):
    """Client request to stop searching or end the active call."""

    type: Literal['leave']


ClientMessage = Annotated[
    JoinQueueMessage
    | OfferMessage
    | AnswerMessage
    | IceCandidateMessage
    | ChatTextMessage
    | NextPeerMessage
    | LeaveQueueMessage,
    Field(discriminator='type'),
]

_client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


def parse_client_message(raw_payload: object) -> ClientMessage:
    """Validate and parse an incoming WebSocket JSON payload into a typed message."""
    return _client_message_adapter.validate_python(raw_payload)


class SearchingMessage(BaseModel):
    """Server notification that the client is waiting in the matchmaking queue."""

    type: Literal['searching'] = 'searching'


class MatchedMessage(BaseModel):
    """Server notification that two peers were paired for a WebRTC session."""

    type: Literal['matched'] = 'matched'
    room_id: str
    initiator: bool
    shared_interests: list[str] = Field(default_factory=list)


class RelayedOfferMessage(BaseModel):
    """Server-relayed SDP offer from the remote peer."""

    type: Literal['offer'] = 'offer'
    description: SdpPayload


class RelayedAnswerMessage(BaseModel):
    """Server-relayed SDP answer from the remote peer."""

    type: Literal['answer'] = 'answer'
    description: SdpPayload


class RelayedIceCandidateMessage(BaseModel):
    """Server-relayed ICE candidate from the remote peer."""

    type: Literal['ice_candidate'] = 'ice_candidate'
    candidate: IceCandidatePayload


class RelayedChatMessage(BaseModel):
    """Server-relayed text chat message from the remote peer."""

    type: Literal['chat'] = 'chat'
    text: str


class PeerLeftMessage(BaseModel):
    """Server notification that the paired peer skipped or disconnected."""

    type: Literal['peer_left'] = 'peer_left'
    reason: Literal['disconnected', 'skipped'] = 'disconnected'


class ErrorMessage(BaseModel):
    """Server error notification for malformed or out-of-state signaling frames."""

    type: Literal['error'] = 'error'
    detail: str


class PresenceMessage(BaseModel):
    """Server broadcast of currently connected and waiting peer counts."""

    type: Literal['presence'] = 'presence'
    online_count: int
    waiting_count: int


ServerMessage = (
    SearchingMessage
    | MatchedMessage
    | RelayedOfferMessage
    | RelayedAnswerMessage
    | RelayedIceCandidateMessage
    | RelayedChatMessage
    | PeerLeftMessage
    | ErrorMessage
    | PresenceMessage
)
