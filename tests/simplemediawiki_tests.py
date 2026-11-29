#!/usr/bin/env python3
"""
Tests for the bundled simplemediawiki.py against a local HTTP server (http.server on 127.0.0.1,
random port, started by the tests; no network access).

Run with:  .venv/bin/python -m unittest tests.simplemediawiki_tests
"""
import base64, gzip, http.server, importlib, json, os, sys, tempfile, threading, unittest, urllib.parse
from datetime import datetime
from unittest import mock

import simplemediawiki

HERE = os.path.dirname(os.path.abspath(__file__))


class FakeApi(http.server.BaseHTTPRequestHandler):
    """ Answers like a MediaWiki api.php; the test sets FakeApi.handler to produce the answers """
    requests = []
    handler = None

    def log_message(self, *args):
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8") if length else ""
        url = urllib.parse.urlsplit(self.path)
        params = dict(urllib.parse.parse_qsl(body or url.query))
        FakeApi.requests.append({"method": self.command, "path": url.path, "params": params, "headers": dict(self.headers)})
        status, headers, data = FakeApi.handler(url.path, params, self.headers)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _answer
    do_POST = _answer


def json_answer(value, gzipped=False, charset="utf-8", cookie=None):
    data = json.dumps(value, ensure_ascii=False).encode(charset or "utf-8")  # real non-ASCII bytes in the charset
    content_type = "application/json" + ("; charset=%s" % charset if charset else "")
    headers = {"Content-Type": content_type}
    if gzipped:
        data = gzip.compress(data)
        headers["Content-Encoding"] = "gzip"
    if cookie:
        headers["Set-Cookie"] = cookie
    return 200, headers, data


class ServerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.api = cls.base + "/w/api.php"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeApi.requests = []
        FakeApi.handler = lambda path, params, headers: json_answer({"ok": params})


class CallTest(ServerTestCase):
    def test_post_with_json_format_and_user_agent(self):
        wiki = simplemediawiki.MediaWiki(self.api, user_agent="yamdwe-test/1")
        result = wiki.call({"action": "query", "meta": "siteinfo", "titles": "Zürich"})
        self.assertEqual(result["ok"], {"action": "query", "meta": "siteinfo", "titles": "Zürich", "format": "json"})
        request = FakeApi.requests[-1]
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["headers"]["User-Agent"], "yamdwe-test/1")
        self.assertEqual(request["headers"]["Accept-Encoding"], "gzip")
        self.assertNotIn("Authorization", request["headers"])

    def test_get(self):
        wiki = simplemediawiki.MediaWiki(self.api)
        data = wiki._fetch_http(self.api, {"action": "query"}, force_get=True)
        self.assertEqual(json.loads(data)["ok"]["format"], "json")
        self.assertEqual(FakeApi.requests[-1]["method"], "GET")
        self.assertTrue(FakeApi.requests[-1]["headers"]["User-Agent"].startswith("python-simplemediawiki/"))

    def test_http_basic_auth(self):
        wiki = simplemediawiki.MediaWiki(self.api, http_user="alice", http_password="sécret")
        wiki.call({"action": "query"})
        expected = base64.b64encode("alice:sécret".encode("utf-8")).decode("ascii")
        self.assertEqual(FakeApi.requests[-1]["headers"]["Authorization"], "Basic " + expected)

    def test_gzip_and_charsets(self):
        wiki = simplemediawiki.MediaWiki(self.api)
        FakeApi.handler = lambda path, params, headers: json_answer({"text": "Zürich"}, gzipped=True)
        self.assertEqual(wiki.call({"action": "query"}), {"text": "Zürich"})
        FakeApi.handler = lambda path, params, headers: json_answer({"text": "Zürich"}, charset="latin-1")
        self.assertEqual(wiki.call({"action": "query"}), {"text": "Zürich"})
        FakeApi.handler = lambda path, params, headers: json_answer({"text": "Zürich"}, charset=None)  # utf-8 by default
        self.assertEqual(wiki.call({"action": "query"}), {"text": "Zürich"})

    def test_non_json_response(self):
        wiki = simplemediawiki.MediaWiki(self.api)
        FakeApi.handler = lambda path, params, headers: (200, {"Content-Type": "text/html"}, b"<html>Login required</html>")
        with self.assertRaises(ValueError) as error:
            wiki.call({"action": "query"})
        # mediawiki.Importer relies on pos and doc to show the response
        self.assertEqual(error.exception.pos, 0)
        self.assertIn("Login required", error.exception.doc)


class CookieTest(ServerTestCase):
    def setUp(self):
        super().setUp()

        def handler(path, params, headers):
            return json_answer({"cookie": headers.get("Cookie")}, cookie="session=abc; Path=/; Max-Age=3600")
        FakeApi.handler = handler

    def test_cookies_are_sent_back(self):
        wiki = simplemediawiki.MediaWiki(self.api)
        self.assertIsNone(wiki.call({"action": "query"})["cookie"])
        self.assertEqual(wiki.call({"action": "query"})["cookie"], "session=abc")

    def test_given_cookiejar(self):
        import http.cookiejar
        # an empty jar is used too (an empty CookieJar is falsy)
        empty = http.cookiejar.CookieJar()
        simplemediawiki.MediaWiki(self.api, cookiejar=empty).call({"action": "query"})
        self.assertEqual([c.name for c in empty], ["session"])
        jar = http.cookiejar.CookieJar()
        jar.set_cookie(http.cookiejar.Cookie(0, "old", "1", None, False, "127.0.0.1", False, False, "/", True,
                                             False, None, False, None, None, {}))
        simplemediawiki.MediaWiki(self.api, cookiejar=jar).call({"action": "query"})
        self.assertEqual(sorted(c.name for c in jar), ["old", "session"])

    def test_cookie_file(self):
        with tempfile.TemporaryDirectory(dir=HERE, prefix=".test-") as tmp:
            path = os.path.join(tmp, "cookies.txt")
            wiki = simplemediawiki.MediaWiki(self.api, cookie_file=path)  # creates the missing file
            self.assertTrue(os.path.exists(path))
            wiki.call({"action": "query"})
            with open(path, encoding="utf-8") as f:
                self.assertIn("session", f.read())
            # a second object loads the saved session
            again = simplemediawiki.MediaWiki(self.api, cookie_file=path)
            self.assertEqual(again.call({"action": "query"})["cookie"], "session=abc")


class LoginTest(ServerTestCase):
    def login_handler(self, final):
        def handler(path, params, headers):
            if params.get("action") != "login":
                return json_answer({})
            if "lgtoken" not in params:
                return json_answer({"login": {"result": "NeedToken", "token": "tok"}})
            return json_answer({"login": {"result": final}})
        return handler

    def test_login_with_token(self):
        FakeApi.handler = self.login_handler("Success")
        wiki = simplemediawiki.MediaWiki(self.api)
        wiki._high_limits = True
        self.assertTrue(wiki.login("alice", "pw"))
        self.assertIsNone(wiki._high_limits)
        self.assertEqual([r["params"].get("lgtoken") for r in FakeApi.requests], [None, "tok"])
        self.assertEqual(FakeApi.requests[0]["params"]["lgname"], "alice")

    def test_login_without_token(self):
        FakeApi.handler = lambda path, params, headers: json_answer({"login": {"result": "Success"}})
        self.assertTrue(simplemediawiki.MediaWiki(self.api).login("alice", "pw"))
        self.assertEqual(len(FakeApi.requests), 1)

    def test_login_failed(self):
        FakeApi.handler = self.login_handler("WrongPass")
        self.assertFalse(simplemediawiki.MediaWiki(self.api).login("alice", "wrong"))
        FakeApi.handler = lambda path, params, headers: json_answer({"login": {"result": "NeedToken", "token": "again"}})
        self.assertFalse(simplemediawiki.MediaWiki(self.api).login("alice", "pw"))  # asks for a token only once

    def test_logout(self):
        wiki = simplemediawiki.MediaWiki(self.api)
        wiki._high_limits = True
        self.assertTrue(wiki.logout())
        self.assertIsNone(wiki._high_limits)
        self.assertEqual(FakeApi.requests[-1]["params"]["action"], "logout")


class SiteTest(ServerTestCase):
    def test_limits(self):
        for rights, expected in ((["read", "apihighlimits"], 5000), (["read"], 500)):
            FakeApi.handler = lambda path, params, headers: json_answer({"query": {"userinfo": {"rights": rights}}})
            wiki = simplemediawiki.MediaWiki(self.api)
            self.assertEqual(wiki.limits(500, 5000), expected)
            self.assertEqual(wiki.limits(500, 5000), expected)  # cached
            self.assertEqual(len([r for r in FakeApi.requests if r["params"].get("meta") == "userinfo"]), 1)
            FakeApi.requests = []

    def test_namespaces(self):
        namespaces = {"-2": {"*": "Medium"}, "-1": {"*": "Spezial"}, "0": {"*": ""}, "6": {"*": "Datei"}}
        FakeApi.handler = lambda path, params, headers: json_answer({"query": {"namespaces": namespaces}})
        wiki = simplemediawiki.MediaWiki(self.api)
        self.assertEqual(wiki.namespaces(), {-2: "Medium", -1: "Spezial", 0: "", 6: "Datei"})
        self.assertEqual(wiki.namespaces(psuedo=False), {0: "", 6: "Datei"})
        self.assertEqual(len(FakeApi.requests), 1)  # cached

    def test_normalize_api_url(self):
        def handler(path, params, headers):
            if path == "/w/api.php":
                return json_answer({"query": {}})
            return 200, {"Content-Type": "text/html"}, b"<html>wiki page</html>"
        FakeApi.handler = handler
        self.assertEqual(simplemediawiki.MediaWiki(self.api).normalize_api_url(), self.api)
        wiki = simplemediawiki.MediaWiki(self.base + "/w/index.php")
        self.assertEqual(wiki.normalize_api_url(), self.api)
        self.assertEqual(wiki._api_url, self.api)
        self.assertIsNone(simplemediawiki.MediaWiki(self.base + "/w/wiki").normalize_api_url())
        self.assertIsNone(simplemediawiki.MediaWiki(self.base + "/x/index.php").normalize_api_url())


class HelperTest(unittest.TestCase):
    def test_parse_date(self):
        self.assertEqual(simplemediawiki.MediaWiki.parse_date("2020-01-02T03:04:05Z"), datetime(2020, 1, 2, 3, 4, 5))

    def test_build_user_agent(self):
        self.assertEqual(simplemediawiki.build_user_agent("yamdwe", "1.0", "https://example.org"),
                         "yamdwe/1.0 python-simplemediawiki/%s (+https://example.org)" % simplemediawiki.__version__)

    def test_without_simplejson(self):
        # the standard json module is used if simplejson is not installed
        with mock.patch.dict(sys.modules, {"simplejson": None}):
            module = importlib.reload(simplemediawiki)
            self.assertEqual(module.json.__name__, "json")
        importlib.reload(simplemediawiki)


if __name__ == "__main__":
    unittest.main()
