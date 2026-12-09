from pydantic import BaseModel


class IceServerConfig(BaseModel):
    """Single STUN or TURN entry formatted for browser RTCPeerConnection."""

    urls: list[str]
    username: str | None = None
    credential: str | None = None


class RtcConfigResponse(BaseModel):
    """WebRTC configuration returned to the Angular client before dialing."""

    iceServers: list[IceServerConfig]
