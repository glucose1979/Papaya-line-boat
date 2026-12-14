import os
import unittest

from fastapi.testclient import TestClient

from app.main import app


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._client_cm = TestClient(app)
        cls.client = cls._client_cm.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._client_cm.__exit__(None, None, None)

    def test_health_and_version(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["site_updated_roc"], "115-12-01")
        version = self.client.get("/api/version")
        self.assertEqual(version.status_code, 200)
        self.assertGreater(version.json()["clause_count"], 400)
        samples = self.client.get("/api/samples")
        self.assertEqual(len(samples.json()["samples"]), 3)

    def test_rejects_national_id_and_missing_key(self):
        blocked = self.client.post("/api/check", json={"note": "病患 A123456789 擬開藥"})
        self.assertEqual(blocked.status_code, 400)
        os.environ.pop("OPENAI_API_KEY", None)
        missing = self.client.post("/api/check", json={"note": "擬開 enzalutamide 160 mg 每日一次"})
        self.assertEqual(missing.status_code, 503)
        self.assertIn("OPENAI_API_KEY", missing.json()["detail"])

    def test_home_has_three_boxes(self):
        html = self.client.get("/").text
        self.assertIn("病歷摘記", html)
        self.assertIn("結果", html)
        self.assertIn("理由與送審清單", html)
        self.assertIn("藥名", html)
        self.assertNotIn("送出前請刪除", html)
        self.assertNotIn("範例：", html)


if __name__ == "__main__":
    unittest.main()
