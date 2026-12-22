"""Small W3C WebDriver client for the real WebView2; no product test hooks."""

import json
import time
import urllib.error
import urllib.request

ELEMENT = "element-6066-11e4-a52e-4f735466cecf"


class AutomationError(RuntimeError):
    """Only locally defined, non-sensitive diagnostic codes cross this boundary."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Local automation and bearer-authenticated gateway traffic never follow redirects.
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def request_json(url, payload=None, method=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data, {"Content-Type": "application/json"}, method=method
    )
    try:
        with HTTP.open(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError:
        # WebDriver messages can echo typed data. Do not forward/persist them.
        raise AutomationError("webdriver_command_failed") from None


def wait_for(predicate, code, seconds=25, fatal_errors=()):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except fatal_errors:
            raise
        except (RuntimeError, OSError):
            pass
        time.sleep(0.2)
    raise AutomationError(code)


def literal(value):
    if '"' not in value:
        return '"' + value + '"'
    if "'" not in value:
        return "'" + value + "'"
    return "concat(" + ",'\"',".join('"' + x + '"' for x in value.split('"')) + ")"


class WebView:
    def __init__(self, driver_port, debug_port):
        self.last_action = {"kind": "attach-webview"}
        self.base = f"http://127.0.0.1:{int(driver_port)}"
        result = request_json(
            self.base + "/session",
            {
                "capabilities": {
                    "alwaysMatch": {
                        "browserName": "webview2",
                        "ms:edgeOptions": {
                            "debuggerAddress": f"127.0.0.1:{int(debug_port)}"
                        },
                    }
                }
            },
        )["value"]
        self.base += "/session/" + result["sessionId"]
        self.command(
            "/timeouts", {"implicit": 2000, "script": 10000, "pageLoad": 20000}
        )

    def command(self, path, payload=None, method=None):
        result = request_json(self.base + path, payload, method)
        value = result.get("value")
        if isinstance(value, dict) and "error" in value:
            raise AutomationError("webdriver_command_failed")
        return value

    def find(self, xpath):
        self.last_action = {"kind": "find-control", "selector": xpath[:300]}
        return self.command("/element", {"using": "xpath", "value": xpath})[ELEMENT]

    def click(self, xpath):
        def enabled_element():
            element = self.find(xpath)
            return (
                element
                if self.command("/element/" + element + "/enabled", method="GET")
                else None
            )

        element = wait_for(enabled_element, "control_still_disabled")
        self.command("/element/" + element + "/click", {})

    def button(self, label):
        label = literal(label)
        self.click(
            f"//button[normalize-space(.)={label} or @aria-label={label} or (contains(concat(' ',normalize-space(@class),' '),' nav ') and starts-with(normalize-space(.),{label}))]"
        )

    def fill(self, label, value, scope=""):
        element = self.find(
            scope + f"//label[span[normalize-space(.)={literal(label)}]]//input"
        )
        self.command("/element/" + element + "/click", {})
        self.command("/element/" + element + "/value", {"text": "\ue009a\ue003"})
        self.command("/element/" + element + "/value", {"text": value})

    def select(self, label, value, scope="", option=None):
        # Radix renders a trigger and a portalled listbox, not a native select.
        self.click(scope + f"//label[span[normalize-space(.)={literal(label)}]]//button[@role='combobox']")
        self.click(f"//*[@role='option' and .//*[normalize-space(.)={literal(option or value)}]]")

    def open_details(self, summary, scope=""):
        selector = scope + f"//details[not(@open)]/summary[starts-with(normalize-space(.),{literal(summary)})]"
        if self.has(selector):
            self.click(selector)

    def page(self, label):
        if label in ("Profils & règles", "Inspecteur"):
            self.open_details("Avancé", "//nav[@aria-label='Navigation principale']")
        self.button(label)

    def switch(self, label, scope=""):
        self.click(scope + f"//label[contains(.,{literal(label)})]//button")

    def text(self):
        return self.command(
            "/execute/sync", {"script": "return document.body.innerText", "args": []}
        )

    def has(self, xpath):
        return bool(self.command("/elements", {"using": "xpath", "value": xpath}))

    def expect_text(self, value):
        self.last_action = {"kind": "expect-text", "label": value[:100]}
        wait_for(lambda: value in self.text(), "visible_text_timeout")

    def read(self, command):
        if command not in ("snapshot", "credentials"):
            raise ValueError("read_only_ipc_required")
        self.last_action = {"kind": "ipc-read", "command": command}
        reply = self.command(
            "/execute/async",
            {
                "script": "const done=arguments[arguments.length-1]; window.__TAURI_INTERNALS__.invoke('engine',{request:{command:arguments[0]}}).then(v=>done({ok:v}),()=>done({error:true}));",
                "args": [command],
            },
        )
        if "ok" not in reply:
            raise AutomationError("ipc_read_failed")
        return reply["ok"]
