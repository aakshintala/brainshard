from base64 import b64decode
from dataclasses import dataclass
import json
import secrets

ENDINGS = {
    "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "audio/mpeg": "mp3", "audio/wav": "wav",
    "audio/flac": "flac", "audio/ogg": "ogg", "audio/webm": "webm", "audio/mp4": "m4a", "video/mp4": "mp4",
}


@dataclass(frozen=True)
class Media:
    """An image, a sound or a video. `id` is its key in the call's `media`."""
    id: str
    media_type: str
    bytes: int


def type_of(data: bytes) -> str:
    """The media type, from how the data begins."""
    if data[4:8] == b"ftyp":
        return "audio/mp4" if data[8:11] == b"M4A" else "video/mp4"
    if data[:4] == b"RIFF":
        return {b"WAVE": "audio/wav", b"WEBP": "image/webp"}.get(data[8:12], "application/octet-stream")
    for start, kind in (
        (b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"ID3", "audio/mpeg"), (b"fLaC", "audio/flac"),
        (b"OggS", "audio/ogg"), (b"\x1aE\xdf\xa3", "audio/webm"),
    ):
        if data.startswith(start):
            return kind
    if len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0:
        return "audio/mpeg"
    return "application/octet-stream"


def store(media, data: bytes) -> dict:
    """Puts it in the app's store under a new id, and says what the core has to know of it."""
    kind = type_of(data)
    id = f"{secrets.token_hex(16)}.{ENDINGS.get(kind, 'bin')}"
    media[id] = data
    return {"id": id, "media_type": kind, "bytes": len(data)}


def take_out(body: bytes, field: str) -> tuple[bytes, list[bytes]]:
    """Takes the base64 strings named `field` out of a JSON body, and leaves empty ones."""
    found = []

    def empty(value):
        if isinstance(value, list):
            return [empty(item) for item in value]
        if isinstance(value, dict):
            return {key: take(item) if key == field and isinstance(item, str) else empty(item) for key, item in value.items()}
        return value

    def take(text):
        found.append(b64decode(text, validate=True))
        return ""

    return json.dumps(empty(json.loads(body))).encode(), found


class Form:
    """A body that is a form with one file in it, for a service."""

    def __init__(self, fields: list[tuple[str, str]], media_type: str, data: bytes):
        self.fields, self.media_type, self.data = fields, media_type, data
        #: The service tells the format from this name.
        self.file_name = f"file.{ENDINGS.get(media_type, 'bin')}"

    def encode(self) -> tuple[str, bytes]:
        """The content type and the bytes of it as multipart/form-data."""
        edge = secrets.token_hex(16)
        parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n' for name, value in self.fields]
        parts.append(f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{self.file_name}"\r\n'
                     f"Content-Type: {self.media_type}\r\n\r\n")
        return f"multipart/form-data; boundary={edge}", "".join(parts).encode() + self.data + f"\r\n--{edge}--\r\n".encode()
