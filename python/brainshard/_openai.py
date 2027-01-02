from http.client import HTTPConnection, HTTPSConnection
import os
from urllib.parse import urlsplit


class OpenAI:
    """Sends requests to OpenAI's API, or to a service at `url` that speaks the same way.

    The key is `api_key` or the environment's OPENAI_API_KEY. `timeout` is how many seconds the service may be silent.
    """

    def __init__(self, api_key: str | None = None, url: str = "https://api.openai.com", timeout: float = 600):
        key = (api_key or os.environ.get("OPENAI_API_KEY", "")).strip()
        # http.client would put a key that it refuses in its error, and so in the log.
        if not key or not key.isascii() or not key.isprintable():
            raise ValueError("no usable API key: give api_key or set OPENAI_API_KEY")
        self._key = key
        self._url = urlsplit(url)
        if self._url.scheme not in ("http", "https") or not self._url.hostname:
            raise ValueError("url has to begin with https:// or http:// and name a host")
        self._timeout = timeout

    def __call__(self, path: str, body: str):
        kind = HTTPSConnection if self._url.scheme == "https" else HTTPConnection
        connection = kind(self._url.hostname, self._url.port, timeout=self._timeout)
        try:
            connection.request("POST", self._url.path.rstrip("/") + path, body.encode(), {
                "Authorization": f"Bearer {self._key}", "Content-Type": "application/json", "Accept": "text/event-stream",
            })
            reply = connection.getresponse()
        except BaseException:
            connection.close()
            raise
        return reply.status, _chunks(connection, reply)


def _chunks(connection, reply):
    try:
        while chunk := reply.read1(65536):
            yield chunk
    finally:
        reply.close()
        connection.close()
