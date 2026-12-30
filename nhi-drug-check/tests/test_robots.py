import unittest

from fastapi.testclient import TestClient

from app.main import app

TAG = "noindex, nofollow, noarchive"


class RobotsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._client_cm = TestClient(app)
        cls.client = cls._client_cm.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._client_cm.__exit__(None, None, None)

    def test_robots_txt(self):
        r = self.client.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/plain"))
        self.assertEqual(r.text, "User-agent: *\nDisallow: /\n")
        self.assertEqual(r.headers.get("x-robots-tag"), TAG)

    def test_robots_header_on_all_responses(self):
        for path in ("/", "/health", "/api/version", "/static/app.js", "/no-such-page"):
            r = self.client.get(path)
            self.assertEqual(r.headers.get("x-robots-tag"), TAG, path)

    def test_meta_robots_in_page(self):
        html = self.client.get("/").text
        self.assertIn('<meta name="robots" content="noindex, nofollow, noarchive">', html)
