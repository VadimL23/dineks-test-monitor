import requests

from src.messenger import MaxApiError, MaxMessenger


class Response:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError("request failed")

    def json(self):
        return self.payload


def test_max_message_uses_chat_and_link_button(monkeypatch):
    captured = {}

    def post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return Response({"message": {"message_id": "mid-1"}})

    monkeypatch.setattr("src.messenger.requests.post", post)
    messenger = MaxMessenger("token", "-123", "https://api.test", "/ca.pem")

    messenger.send("Тендер", "https://ati.su/tenders/1")

    assert captured["url"] == "https://api.test/messages"
    assert captured["params"] == {"chat_id": "-123"}
    assert captured["headers"]["Authorization"] == "token"
    assert captured["verify"] == "/ca.pem"
    assert captured["json"]["attachments"][0]["payload"]["buttons"][0][0]["url"] == (
        "https://ati.su/tenders/1"
    )


def test_max_api_error_is_explicit(monkeypatch):
    monkeypatch.setattr(
        "src.messenger.requests.post",
        lambda *args, **kwargs: Response(
            {"success": False, "message": "chat not found"}
        ),
    )
    messenger = MaxMessenger("token", "-123", "https://api.test")

    try:
        messenger.send("Тендер", "https://ati.su/tenders/1")
    except MaxApiError as exc:
        assert str(exc) == "chat not found"
    else:
        raise AssertionError("MaxApiError was not raised")
