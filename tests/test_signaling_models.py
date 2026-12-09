import pytest
from pydantic import ValidationError

from app.models.signaling import (
    AnswerMessage,
    ChatTextMessage,
    IceCandidateMessage,
    JoinQueueMessage,
    LeaveQueueMessage,
    NextPeerMessage,
    OfferMessage,
    parse_client_message,
)


def test_parse_join_normalizes_and_limits_interests() -> None:
    msg = parse_client_message(
        {
            'type': 'join',
            'interests': [
                ' Tech ',
                'tech',
                'music,',
                '',
                'gaming',
                'movies',
                'books',
                'ai',
                'rust',
                'angular',
                'extra-tag-ignored',
            ],
        }
    )

    assert isinstance(msg, JoinQueueMessage)
    assert msg.interests == ['tech', 'music', 'gaming', 'movies', 'books', 'ai', 'rust', 'angular']


def test_parse_offer_and_answer() -> None:
    offer = parse_client_message(
        {'type': 'offer', 'description': {'type': 'offer', 'sdp': 'v=0\r\no=- 1 2 IN IP4'}}
    )
    answer = parse_client_message(
        {'type': 'answer', 'description': {'type': 'answer', 'sdp': 'v=0\r\no=- 3 4 IN IP4'}}
    )

    assert isinstance(offer, OfferMessage)
    assert offer.description.type == 'offer'
    assert isinstance(answer, AnswerMessage)
    assert answer.description.type == 'answer'


def test_parse_ice_candidate_and_control_messages() -> None:
    ice = parse_client_message(
        {
            'type': 'ice_candidate',
            'candidate': {
                'candidate': 'candidate:1 1 udp 2122260223 192.168.1.2 54321 typ host',
                'sdpMid': '0',
                'sdpMLineIndex': 0,
            },
        }
    )
    chat = parse_client_message({'type': 'chat', 'text': '  hello stranger  '})
    next_msg = parse_client_message({'type': 'next'})
    leave_msg = parse_client_message({'type': 'leave'})

    assert isinstance(ice, IceCandidateMessage)
    assert ice.candidate.sdpMid == '0'
    assert isinstance(chat, ChatTextMessage)
    assert chat.text == 'hello stranger'
    assert isinstance(next_msg, NextPeerMessage)
    assert isinstance(leave_msg, LeaveQueueMessage)


def test_parse_rejects_blank_chat_and_unknown_type() -> None:
    with pytest.raises(ValidationError):
        parse_client_message({'type': 'chat', 'text': '   '})

    with pytest.raises(ValidationError):
        parse_client_message({'type': 'unknown_event'})
