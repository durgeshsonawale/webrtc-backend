from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.models.rtc import IceServerConfig, RtcConfigResponse

router = APIRouter(tags=['rtc'])


@router.get('/rtc-config', response_model=RtcConfigResponse, response_model_exclude_none=True)
async def get_rtc_config(settings: Settings = Depends(get_settings)) -> RtcConfigResponse:
    """Return STUN and optional TURN server configuration for RTCPeerConnection."""
    ice_servers: list[IceServerConfig] = []

    if settings.stun_urls:
        ice_servers.append(IceServerConfig(urls=settings.stun_urls))

    if settings.turn_urls:
        ice_servers.append(
            IceServerConfig(
                urls=settings.turn_urls,
                username=settings.turn_username or None,
                credential=settings.turn_credential or None,
            )
        )

    return RtcConfigResponse(iceServers=ice_servers)
