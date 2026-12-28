import unittest

from engine.protocol import Envelope, ProtocolError, PROTOCOL_VERSION


class ProtocolTests(unittest.TestCase):
    def test_envelope_round_trip(self):
        message = Envelope("progress", request_id="r1", job_id="j1", payload={"value": 50})
        decoded = Envelope.from_dict(message.to_dict())
        self.assertEqual(decoded.protocol_version, PROTOCOL_VERSION)
        self.assertEqual(decoded.payload, {"value": 50})

    def test_rejects_unknown_version_and_type(self):
        with self.assertRaises(ProtocolError):
            Envelope.from_dict({"protocol_version": 2, "message_type": "ready", "payload": {}})
        with self.assertRaises(ProtocolError):
            Envelope.from_dict({"protocol_version": 1, "message_type": "unknown", "payload": {}})

    def test_rejects_non_object_payload(self):
        with self.assertRaises(ProtocolError):
            Envelope.from_dict({"protocol_version": 1, "message_type": "ready", "payload": []})
