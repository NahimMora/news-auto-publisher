import os
import sys

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from wix.dashboard_token_manager import get_dashboard_tokens


class WixPinClient:
    BASE_URL = "https://manage.wix.com/_api/communities-blog-node-api/v3"

    def __init__(self):
        pass

    def _headers(self):
        tokens = get_dashboard_tokens()
        return {
            "Authorization": tokens["authorization"],
            "Content-Type": "application/json",
            "x-wix-client-artifact-id": "communities-blog-bm",
            "x-xsrf-token": tokens["xsrf_token"],
        }

    def pin_post(self, post_id: str) -> bool:
        url = f"{self.BASE_URL}/posts/{post_id}/pin"
        payload = {"postId": post_id}

        response = requests.post(
            url,
            headers=self._headers(),
            json=payload,
            timeout=10,
        )

        if response.status_code == 200:
            return True

        raise RuntimeError(f"Wix pin failed {response.status_code}: {response.text}")

    def unpin_post(self, post_id: str) -> bool:
        url = f"{self.BASE_URL}/posts/{post_id}/unpin"
        payload = {"postId": post_id}

        response = requests.post(
            url,
            headers=self._headers(),
            json=payload,
            timeout=10,
        )

        if response.status_code == 200:
            return True

        raise RuntimeError(f"Wix unpin failed {response.status_code}: {response.text}")
