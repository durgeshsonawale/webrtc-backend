import json

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.models.signaling import (
    AnswerMessage,
    ChatTextMessage,
    ErrorMessage,
    IceCandidateMessage,
    JoinQueueMessage,
    LeaveQueueMessage,
    NextPeerMessage,
    OfferMessage,
    RelayedAnswerMessage,
    RelayedChatMessage,
    RelayedIceCandidateMessage,
    RelayedOfferMessage,
    parse_client_message,
)
from app.services.matchmaking import MatchmakingManager

router = APIRouter(tags=['signaling'])


def get_matchmaking_manager(websocket: WebSocket) -> MatchmakingManager:
    """Resolve the application's shared MatchmakingManager from app state."""
    return websocket.app.state.matchmaking


@router.websocket('/ws')
async def signaling_websocket(
    websocket: WebSocket,
    manager: MatchmakingManager = Depends(get_matchmaking_manager),
) -> None:
    """Handle a peer's WebSocket lifecycle for matchmaking, WebRTC signaling, and chat."""
    await websocket.accept()
    session = await manager.register(websocket)

    try:
        while True:
            raw_text = await websocket.receive_text()

            try:
                raw_payload = json.loads(raw_text)
                message = parse_client_message(raw_payload)
            except json.JSONDecodeError:
                await websocket.send_json(
                    ErrorMessage(detail='Invalid JSON payload.').model_dump()
                )
                continue
            except ValidationError:
                await websocket.send_json(
                    ErrorMessage(detail='Invalid signaling message.').model_dump()
                )
                continue

            match message:
                case JoinQueueMessage(interests=interests):
                    await manager.join_queue(session.peer_id, interests=interests)
                case OfferMessage(description=description):
                    await manager.relay_to_partner(
                        session.peer_id, RelayedOfferMessage(description=description)
                    )
                case AnswerMessage(description=description):
                    await manager.relay_to_partner(
                        session.peer_id, RelayedAnswerMessage(description=description)
                    )
                case IceCandidateMessage(candidate=candidate):
                    await manager.relay_to_partner(
                        session.peer_id, RelayedIceCandidateMessage(candidate=candidate)
                    )
                case ChatTextMessage(text=text):
                    await manager.relay_to_partner(
                        session.peer_id, RelayedChatMessage(text=text)
                    )
                case NextPeerMessage():
                    await manager.next_peer(session.peer_id)
                case LeaveQueueMessage():
                    await manager.leave(session.peer_id)
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(session.peer_id)
