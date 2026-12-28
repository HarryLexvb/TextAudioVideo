import json
from pathlib import Path

import pytest

from engine.protocol import Envelope, ProtocolError


def test_shared_event_fixtures():
    fixtures = json.loads((Path(__file__).parents[1] / "contracts/events-v1.json").read_text())
    for message in fixtures:
        parsed = Envelope.from_dict(message)
        assert parsed.message_type == message["message_type"]
        assert parsed.payload == message["payload"]


@pytest.mark.parametrize("message", [None, [], {}, {"protocol_version": True},
    {"protocol_version": 2}, {"protocol_version": 1, "message_type": "unknown"},
    {"protocol_version": 1, "message_type": "hello", "payload": []},
    {"protocol_version": 1, "message_type": "hello", "job_id": 1}])
def test_invalid_contracts(message):
    with pytest.raises(ProtocolError):
        Envelope.from_dict(message)
