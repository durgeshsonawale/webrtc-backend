import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError

from app.models.rooms import (
    CreateRoomRequest,
    RoomAnswerMessage,
    RoomChatMessage,
    RoomErrorMessage,
    RoomIceCandidateMessage,
    RoomListResponse,
    RoomMediaStateMessage,
    RoomOfferMessage,
    RoomRelayedAnswerMessage,
    RoomRelayedIceMessage,
    RoomRelayedOfferMessage,
    RoomSummary,
    parse_room_client_message,
)
from app.services.rooms import RoomManager

rest_router = APIRouter(prefix='/rooms', tags=['rooms'])
ws_router = APIRouter(tags=['rooms-signaling'])


def get_room_manager_http(request: Request) -> RoomManager:
    """Resolve the application's shared RoomManager for HTTP routes."""
    return request.app.state.rooms


def get_room_manager_ws(websocket: WebSocket) -> RoomManager:
    """Resolve the application's shared RoomManager for WebSocket routes."""
    return websocket.app.state.rooms


@rest_router.get('', response_model=RoomListResponse)
async def list_rooms(manager: RoomManager = Depends(get_room_manager_http)) -> RoomListResponse:
    """List active public topic rooms."""
    return RoomListResponse(rooms=await manager.list_public_rooms())


@rest_router.post('', response_model=RoomSummary, status_code=status.HTTP_201_CREATED)
async def create_room(
    payload: CreateRoomRequest,
    manager: RoomManager = Depends(get_room_manager_http),
) -> RoomSummary:
    """Create a new topic-based WebRTC room (2-4 participants)."""
    return await manager.create_room(payload)


@rest_router.get('/{room_id}', response_model=RoomSummary)
async def get_room(
    room_id: str,
    manager: RoomManager = Depends(get_room_manager_http),
) -> RoomSummary:
    """Fetch metadata for a public or invite-only topic room."""
    room = await manager.get_room(room_id)
    if room is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Room not found.')
    return room


@ws_router.websocket('/ws/rooms/{room_id}')
async def room_websocket(
    websocket: WebSocket,
    room_id: str,
    name: str | None = Query(default=None),
    manager: RoomManager = Depends(get_room_manager_ws),
) -> None:
    """Handle multi-peer WebRTC mesh signaling, media state, and chat inside a topic room."""
    await websocket.accept()
    joined, error = await manager.join_room(room_id, websocket, display_name=name)
    if error is not None or joined is None:
        await websocket.send_json(
            RoomErrorMessage(detail=error or 'Unable to join room.').model_dump()
        )
        await websocket.close(code=4004 if error == 'Room not found.' else 4008)
        return

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                raw_payload = json.loads(raw_text)
                message = parse_room_client_message(raw_payload)
            except json.JSONDecodeError:
                await websocket.send_json(
                    RoomErrorMessage(detail='Invalid JSON payload.').model_dump()
                )
                continue
            except ValidationError:
                await websocket.send_json(
                    RoomErrorMessage(detail='Invalid room signaling message.').model_dump()
                )
                continue

            match message:
                case RoomOfferMessage(to_peer_id=to_peer_id, description=description):
                    await manager.relay_to_peer(
                        room_id,
                        joined.peer_id,
                        to_peer_id,
                        RoomRelayedOfferMessage(
                            from_peer_id=joined.peer_id, description=description
                        ),
                    )
                case RoomAnswerMessage(to_peer_id=to_peer_id, description=description):
                    await manager.relay_to_peer(
                        room_id,
                        joined.peer_id,
                        to_peer_id,
                        RoomRelayedAnswerMessage(
                            from_peer_id=joined.peer_id, description=description
                        ),
                    )
                case RoomIceCandidateMessage(to_peer_id=to_peer_id, candidate=candidate):
                    await manager.relay_to_peer(
                        room_id,
                        joined.peer_id,
                        to_peer_id,
                        RoomRelayedIceMessage(
                            from_peer_id=joined.peer_id, candidate=candidate
                        ),
                    )
                case RoomChatMessage(text=text):
                    await manager.broadcast_chat(room_id, joined.peer_id, text)
                case RoomMediaStateMessage(
                    muted=muted,
                    cam_on=cam_on,
                    hand_raised=hand_raised,
                    screen_sharing=screen_sharing,
                ):
                    await manager.update_media_state(
                        room_id,
                        joined.peer_id,
                        muted=muted,
                        cam_on=cam_on,
                        hand_raised=hand_raised,
                        screen_sharing=screen_sharing,
                    )
    except WebSocketDisconnect:
        pass
    finally:
        await manager.leave_room(room_id, joined.peer_id)
