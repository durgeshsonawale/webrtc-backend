import json
import time

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from pydantic import ValidationError

from app.models.jam import (
    CreateJamRequest,
    JamAnswerMessage,
    JamErrorMessage,
    JamIceCandidateMessage,
    JamOfferMessage,
    JamPingMessage,
    JamPongMessage,
    JamReactMessage,
    JamRelayedAnswerMessage,
    JamRelayedIceMessage,
    JamRelayedOfferMessage,
    JamSummaryResponse,
    JamSyncUpdateMessage,
    JamVoiceStateMessage,
    JamWhisperMessage,
    parse_jam_client_message,
)
from app.services.jam import JamManager

rest_router = APIRouter(prefix='/jam', tags=['jam'])
ws_router = APIRouter(tags=['jam-signaling'])


def get_jam_manager_http(request: Request) -> JamManager:
    """Resolve the shared JamManager for HTTP routes."""
    return request.app.state.jam


def get_jam_manager_ws(websocket: WebSocket) -> JamManager:
    """Resolve the shared JamManager for WebSocket routes."""
    return websocket.app.state.jam


@rest_router.post('', response_model=JamSummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_jam(
    payload: CreateJamRequest,
    manager: JamManager = Depends(get_jam_manager_http),
) -> JamSummaryResponse:
    """Create a private 2-seat After Hours co-listen invite code."""
    return await manager.create_jam(payload)


@rest_router.get('/{code}', response_model=JamSummaryResponse)
async def get_jam(
    code: str,
    manager: JamManager = Depends(get_jam_manager_http),
) -> JamSummaryResponse:
    """Fetch live metadata and track snapshot for a Duo invite code."""
    summary = await manager.get_jam(code)
    if summary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Duo session not found.')
    return summary


@ws_router.websocket('/ws/jam/{code}')
async def jam_websocket(
    websocket: WebSocket,
    code: str,
    name: str | None = Query(default=None),
    manager: JamManager = Depends(get_jam_manager_ws),
) -> None:
    """Synchronize 2-seat Shared DJ playback, whispers, reactions, and optional voice."""
    await websocket.accept()
    joined, error = await manager.join_jam(code, websocket, display_name=name)
    if error is not None or joined is None:
        await websocket.send_json(
            JamErrorMessage(detail=error or 'Unable to join Duo session.').model_dump()
        )
        await websocket.close(code=4004 if error == 'Duo session not found.' else 4008)
        return

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                raw_payload = json.loads(raw_text)
                message = parse_jam_client_message(raw_payload)
            except json.JSONDecodeError:
                await websocket.send_json(
                    JamErrorMessage(detail='Invalid JSON payload.').model_dump()
                )
                continue
            except ValidationError:
                await websocket.send_json(
                    JamErrorMessage(detail='Invalid Duo jam message.').model_dump()
                )
                continue

            match message:
                case JamSyncUpdateMessage():
                    await manager.apply_sync_update(code, joined.peer_id, message)
                case JamWhisperMessage(text=text):
                    await manager.broadcast_whisper(code, joined.peer_id, text)
                case JamReactMessage(emoji=emoji):
                    await manager.broadcast_react(code, joined.peer_id, emoji)
                case JamVoiceStateMessage(mic_on=mic_on, speaking=speaking):
                    await manager.update_voice_state(code, joined.peer_id, mic_on, speaking)
                case JamOfferMessage(description=description):
                    await manager.relay_rtc_to_partner(
                        code,
                        joined.peer_id,
                        JamRelayedOfferMessage(from_peer_id=joined.peer_id, description=description),
                    )
                case JamAnswerMessage(description=description):
                    await manager.relay_rtc_to_partner(
                        code,
                        joined.peer_id,
                        JamRelayedAnswerMessage(
                            from_peer_id=joined.peer_id, description=description
                        ),
                    )
                case JamIceCandidateMessage(candidate=candidate):
                    await manager.relay_rtc_to_partner(
                        code,
                        joined.peer_id,
                        JamRelayedIceMessage(from_peer_id=joined.peer_id, candidate=candidate),
                    )
                case JamPingMessage(client_ts=client_ts):
                    await websocket.send_json(
                        JamPongMessage(client_ts=client_ts, server_time=time.time()).model_dump()
                    )
    except WebSocketDisconnect:
        pass
    finally:
        await manager.leave_jam(code, joined.peer_id)
