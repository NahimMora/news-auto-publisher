from selenium.common.exceptions import TimeoutException

from meta.wpp_client import WhatsAppClient


class FakeDriver:
    def __init__(
        self,
        *,
        cdp_updates_url=False,
        script_updates_url=False,
        get_updates_url=True,
        get_raises=None,
    ):
        self.current_url = "about:blank"
        self.cdp_updates_url = cdp_updates_url
        self.script_updates_url = script_updates_url
        self.get_updates_url = get_updates_url
        self.get_raises = get_raises
        self.calls = []
        self.stopped = False
        self.page_load_timeout = None

    def set_page_load_timeout(self, timeout):
        self.page_load_timeout = timeout
        self.calls.append(("set_page_load_timeout", timeout))

    def execute_cdp_cmd(self, command, params):
        self.calls.append(("cdp", command, params))
        if self.cdp_updates_url:
            self.current_url = params["url"]

    def execute_script(self, script, *args):
        self.calls.append(("script", script, args))
        if "window.location.assign" in script and self.script_updates_url:
            self.current_url = args[0]
        if "window.stop" in script:
            self.stopped = True

    def get(self, url):
        self.calls.append(("get", url))
        if self.get_updates_url:
            self.current_url = url
        if self.get_raises:
            raise self.get_raises


def test_wpp_navigate_uses_cdp_without_driver_get():
    driver = FakeDriver(cdp_updates_url=True)
    client = WhatsAppClient(driver)

    assert client._navigate(client.url, settle_timeout=0)

    assert ("get", client.url) not in driver.calls
    assert driver.current_url == client.url


def test_wpp_navigate_falls_back_to_js_location():
    driver = FakeDriver(cdp_updates_url=False, script_updates_url=True)
    client = WhatsAppClient(driver)

    assert client._navigate(client.url, settle_timeout=0)

    assert ("get", client.url) not in driver.calls
    assert driver.current_url == client.url


def test_wpp_navigate_stops_loading_after_driver_get_timeout():
    driver = FakeDriver(
        cdp_updates_url=False,
        script_updates_url=False,
        get_updates_url=True,
        get_raises=TimeoutException("timeout"),
    )
    client = WhatsAppClient(driver)

    assert client._navigate(client.url, page_load_timeout=1, settle_timeout=0)

    assert ("get", client.url) in driver.calls
    assert driver.stopped is True
