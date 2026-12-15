import requests


class MaxApiError(RuntimeError):
    pass


class MaxMessenger:
    def __init__(self, token, chat_id, api_base_url, ca_bundle=None):
        if not token:
            raise ValueError("MAX_TOKEN is not set")
        if not chat_id:
            raise ValueError("MAX_CHAT_ID is not set")
        self.token = token
        self.chat_id = str(chat_id)
        self.api_base_url = api_base_url.rstrip("/")
        self.ca_bundle = ca_bundle

    def send(self, text, url):
        response = requests.post(
            "{}/messages".format(self.api_base_url),
            params={"chat_id": self.chat_id},
            headers={
                "Authorization": self.token,
                "Content-Type": "application/json",
            },
            json={
                "text": text,
                "disable_link_preview": True,
                "attachments": [
                    {
                        "type": "inline_keyboard",
                        "payload": {
                            "buttons": [
                                [
                                    {
                                        "type": "link",
                                        "text": "Открыть тендер",
                                        "url": url,
                                    }
                                ]
                            ]
                        },
                    }
                ],
            },
            timeout=30,
            verify=self.ca_bundle or True,
        )
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and data.get("success") is False:
            raise MaxApiError(data.get("message") or "MAX returned an error")
        return data

