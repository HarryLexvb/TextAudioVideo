"""Only the external transcription is stubbed; all media processing is real."""
import sys
import faulthandler

from engine.server import EngineServer
from text_audio_video.infrastructure.api import ApiClient


class LocalApi(ApiClient):
    def transcribe(self, audio_path, api_key):
        return {"words": [{"word": "Texto", "start": 0.0, "end": 0.2},
                          {"word": "de", "start": 0.2, "end": 0.4},
                          {"word": "prueba", "start": 0.4, "end": 0.9}]}


if __name__ == "__main__":
    faulthandler.dump_traceback_later(20, repeat=True)
    protocol_stream = sys.stdout
    sys.stdout = sys.stderr
    server = EngineServer(api=LocalApi(), event_stream=protocol_stream)
    server.start()
