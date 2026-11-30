from django.test import SimpleTestCase


class HealthEndpointTests(SimpleTestCase):
    def test_healthz_returns_only_status_payload(self) -> None:
        response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "application/json")
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(response.content, b'{"status": "ok"}')

    def test_healthz_does_not_query_database(self) -> None:
        response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 200)

    def test_healthz_rejects_post(self) -> None:
        response = self.client.post("/healthz/")

        self.assertEqual(response.status_code, 405)
