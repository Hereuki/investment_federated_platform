"""A small model server on 127.0.0.1 for the tests. No test uses the internet.

It serves <base>/<repo>/resolve/<revision>/<file> like the real model site, supports HTTP
Range, and can be told to misbehave (see FakeSite.rules).
"""

import hashlib
import http.server
import json
import threading

import pytest

LLM_REPO = "Test/tiny-llm"
LLM_FILE = "tiny.gguf"
EMBED_REPO = "Test/tiny-embed"
REVISION_LLM = "a" * 40
REVISION_EMBED = "b" * 40
LICENCES = {LLM_REPO: "Apache-2.0", EMBED_REPO: "MIT"}


def content(name, size):
    """Deterministic bytes that differ per file."""
    seed = hashlib.sha256(name.encode()).digest()
    return (seed * (size // len(seed) + 1))[:size]


FILES = {
    (LLM_REPO, REVISION_LLM, LLM_FILE): content("llm", 3 * 1024 * 1024 + 123),
    (EMBED_REPO, REVISION_EMBED, "config.json"): content("config", 743),
    (EMBED_REPO, REVISION_EMBED, "tokenizer.json"): content("tokenizer", 70_000),
    (EMBED_REPO, REVISION_EMBED, "onnx/model.onnx"): content("onnx", 1024 * 1024 + 7),
    (EMBED_REPO, REVISION_EMBED, "empty.txt"): b"",
}


class FakeSite:
    def __init__(self):
        self.files = {f"/{repo}/resolve/{revision}/{name}": data for (repo, revision, name), data in FILES.items()}
        self.requests = []  # (path, Range header or None)
        self.headers = []  # the headers of every request, as a dict
        # path suffix -> rule. Rules: {"redirect": True}, {"redirect": True, "to_host": name},
        # {"drop_after": n, "times": k}, {"ignore_range": True}, {"status": code, "times": k},
        # {"body": bytes}. A rule with "times" may name the rule that follows it: "then".
        # "ignore_range" and "drop_after" together: every answer starts the file again and
        # breaks at the same place.
        self.rules = {}
        self.lock = threading.Lock()
        self.port = 0

    def rule_for(self, path):
        for suffix, rule in self.rules.items():
            if path.endswith(suffix):
                return rule
        return {}

    def use(self, path):
        """The rule for this request and whether it still applies. Counts "times" down; when
        they are used up and the rule names a "then", that rule takes its place."""
        rule = self.rule_for(path)
        times = rule.get("times")
        active = times is None or times > 0
        if times is not None and times > 0:
            rule["times"] = times - 1
            if rule["times"] == 0 and "then" in rule:
                for suffix in list(self.rules):
                    if self.rules[suffix] is rule:
                        self.rules[suffix] = rule["then"]
        return rule, active


def _handler(site):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            path = self.path
            range_header = self.headers.get("Range")
            with site.lock:
                site.requests.append((path, range_header))
                site.headers.append(dict(self.headers.items()))
                rule, active = site.use(path)

            if path.startswith("/cdn"):
                path = path[len("/cdn"):]
            elif rule.get("redirect"):
                self.send_response(302)
                other = rule.get("to_host")  # another name for this same server
                self.send_header("Location", (f"http://{other}:{site.port}" if other else "") + "/cdn" + path)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if active and "status" in rule:
                self.send_response(rule["status"])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            data = rule.get("body", site.files.get(path))
            if data is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            start = 0
            if range_header and not rule.get("ignore_range"):
                start = int(range_header.split("=")[1].split("-")[0])
                if start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            else:
                self.send_response(200)
            body = data[start:]
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if active and "drop_after" in rule:
                self.wfile.write(body[: rule["drop_after"]])
                self.wfile.flush()
                self.close_connection = True
                self.connection.close()  # break the line in the middle of the file
                return
            self.wfile.write(body)

    return Handler


@pytest.fixture
def site():
    fake = FakeSite()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake))
    server.handle_error = lambda request, client_address: None  # a line cut on purpose is no news
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.port = server.server_address[1]
    fake.base_url = f"http://127.0.0.1:{fake.port}"
    yield fake
    server.shutdown()
    server.server_close()


@pytest.fixture
def lock_file(tmp_path):
    """A pins file that pins the files of the fake site."""
    models = {}
    for (repo, revision, name), data in FILES.items():
        models.setdefault(
            repo, {"repo": repo, "revision": revision, "licence": LICENCES[repo], "files": []}
        )["files"].append(
            {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        )
    path = tmp_path / "pins.json"
    path.write_text(json.dumps({"pins_version": 1, "models": list(models.values())}), encoding="utf-8")
    return str(path)


@pytest.fixture
def models(tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    return str(folder)
