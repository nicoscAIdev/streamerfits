import httpx
import pytest

from streamerfits.kick import KickAuthError, KickClient, KickError

ITEM = {
    "id": "uuid-1",
    "title": "Hola",
    "category": {"id": 1, "name": "Just Chatting"},
    "broadcaster_user": {"id": 42, "username": "x"},
    "started_at": "2026-12-26T01:00:00Z",
    "thumbnail": "https://img.example/t.jpeg?height=720",
}


class Server:
    def __init__(self, api, expires_in=3600):
        self.api, self.expires_in = api, expires_in
        self.tokens = 0
        self.requests = []

    def __call__(self, request):
        if request.url.path == "/oauth/token":
            self.tokens += 1
            return httpx.Response(200, json={"access_token": f"t{self.tokens}", "expires_in": self.expires_in})
        self.requests.append(request)
        return self.api(request)


def client(server):
    return KickClient("id", "secret", transport=httpx.MockTransport(server))


def test_livestream_and_token_reuse():
    server = Server(lambda r: httpx.Response(200, json={"data": [ITEM]}))
    kick = client(server)
    live = kick.get_livestream(42)
    kick.get_livestream(42)
    assert (live.id, live.category, live.started_at.isoformat()) == (
        "uuid-1", "Just Chatting", "2026-12-26T01:00:00+00:00")
    assert server.tokens == 1
    assert server.requests[0].url.params["user_id"] == "42"


def test_token_renewed_when_expired():
    server = Server(lambda r: httpx.Response(200, json={"data": []}), expires_in=30)
    kick = client(server)
    assert kick.get_livestream(42) is None
    kick.get_livestream(42)
    assert server.tokens == 2


def test_token_renewed_after_401():
    server = Server(lambda r: httpx.Response(200, json={"data": []})
                    if r.headers["authorization"] == "Bearer t2" else httpx.Response(401))
    assert client(server).get_livestream(42) is None
    assert server.tokens == 2


def test_bad_credentials():
    kick = KickClient("a", "b", transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(KickAuthError):
        kick.get_livestream(42)


@pytest.mark.parametrize("response", [
    httpx.Response(500),
    httpx.Response(200, text="<html>"),
    httpx.Response(200, json={"message": "sin data"}),
    httpx.Response(200, json={"data": [{"id": "x"}]}),
])
def test_bad_responses_are_errors_not_offline(response):
    with pytest.raises(KickError):
        client(Server(lambda r: response)).get_livestream(42)


def test_network_error_and_retry_after():
    def boom(request):
        raise httpx.ConnectError("sin red")
    with pytest.raises(KickError):
        client(Server(boom)).get_livestream(42)
    with pytest.raises(KickError) as e:
        client(Server(lambda r: httpx.Response(429, headers={"retry-after": "7"}))).get_livestream(42)
    assert e.value.retry_after == 7


def test_thumbnail_url_is_untouched_and_unauthenticated():
    server = Server(lambda r: httpx.Response(200, content=b"img"))
    assert client(server).download_thumbnail(ITEM["thumbnail"]).content == b"img"
    assert str(server.requests[0].url) == ITEM["thumbnail"]
    assert "authorization" not in server.requests[0].headers
