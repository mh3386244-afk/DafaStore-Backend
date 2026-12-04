from django.test import TestCase
from rest_framework.test import APIClient

from store.tests.utils import add_to_cart, login, make_product, register

PROTECTED = [
    ("get", "/api/cart/"),
    ("post", "/api/cart/add/"),
    ("patch", "/api/cart/items/1/"),
    ("delete", "/api/cart/items/1/remove/"),
    ("get", "/api/orders/"),
    ("post", "/api/orders/create/"),
    ("get", "/api/orders/1/"),
    ("get", "/api/auth/me/"),
]


def call(client, method, url):
    if method in ("post", "patch", "put"):
        return getattr(client, method)(url, {}, format="json")
    return getattr(client, method)(url)


def cors_headers(resp):
    return {k: v for k, v in resp.items() if k.lower().startswith("access-control")}


class CorsTests(TestCase):
    """Angular dev server origin from CORS_ALLOWED_ORIGINS."""

    ANGULAR = "http://localhost:4200"

    def test_preflight_from_angular_is_allowed(self):
        resp = self.client.options(
            "/api/auth/login/",
            HTTP_ORIGIN=self.ANGULAR,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization, content-type",
        )
        print("   preflight POST /api/auth/login/ ->", resp.status_code, cors_headers(resp))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get("Access-Control-Allow-Origin"), self.ANGULAR)
        allowed = resp.get("Access-Control-Allow-Headers", "").lower()
        self.assertIn("authorization", allowed)
        self.assertIn("content-type", allowed)

    def test_preflight_for_every_method_the_frontend_uses(self):
        for method, url in (("PATCH", "/api/cart/items/1/"), ("DELETE", "/api/cart/items/1/remove/"), ("POST", "/api/orders/create/"), ("PUT", "/api/products/1/")):
            resp = self.client.options(url, HTTP_ORIGIN=self.ANGULAR, HTTP_ACCESS_CONTROL_REQUEST_METHOD=method)
            print(f"   preflight {method} {url} ->", resp.status_code, resp.get("Access-Control-Allow-Methods"))
            self.assertEqual(resp.status_code, 200)
            self.assertIn(method, resp.get("Access-Control-Allow-Methods", "").upper())

    def test_allowed_origin_gets_header_on_real_response(self):
        make_product()
        resp = self.client.get("/api/products/", HTTP_ORIGIN=self.ANGULAR)
        self.assertEqual(resp.get("Access-Control-Allow-Origin"), self.ANGULAR)
        print("   GET /api/products/ with Angular origin ->", cors_headers(resp))

    def test_other_origins_are_not_allowed(self):
        make_product()
        for origin in ("http://evil.example.com", "http://localhost:3000", "http://localhost:4201"):
            resp = self.client.get("/api/products/", HTTP_ORIGIN=origin)
            print(f"   origin {origin} ->", resp.status_code, cors_headers(resp))
            self.assertIsNone(resp.get("Access-Control-Allow-Origin"))


class UrlContractTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        make_product()

    def test_missing_trailing_slash(self):
        resp = self.client.post("/api/auth/login", {"email": "a@example.com", "password": "whatever123"})
        print("   POST /api/auth/login (no slash) ->", resp.status_code, resp.get("Location"))
        self.assertEqual(resp.status_code, 301)
        resp = self.client.get("/api/products", follow=False)
        print("   GET  /api/products (no slash) ->", resp.status_code, resp.get("Location"))
        resp = self.client.get("/api/products/", follow=False)
        print("   GET  /api/products/ (with slash) ->", resp.status_code)

    def test_unknown_urls(self):
        for url in ("/", "/api/", "/api/auth/", "/api/cart/1/", "/api/admin/orders/"):
            resp = self.client.get(url)
            body = resp.json() if resp["Content-Type"].startswith("application/json") else resp["Content-Type"]
            print(f"   GET {url} ->", resp.status_code, body)

    def test_unauthenticated_access_to_protected_endpoints(self):
        for method, url in PROTECTED:
            resp = call(self.client, method, url)
            print(f"   {method.upper():6} {url} (anonymous) ->", resp.status_code, resp.json())

    def test_browser_request_gets_html(self):
        resp = self.client.get("/api/products/", HTTP_ACCEPT="text/html")
        print("   GET /api/products/ with Accept: text/html ->", resp.status_code, resp.get("Content-Type"))


class SampleFlowProbe(TestCase):
    """Prints real responses of the main happy path, as the frontend will see them."""

    def test_probe_sample_flow(self):
        client = APIClient()
        print("\n   register ->", register(client, phone="01012345678").status_code)
        tokens = login(client, "new@example.com").json()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        from store.models import User

        self.assertEqual(client.get("/api/auth/me/").status_code, 200)
        print("   GET /api/auth/me/ ->", client.get("/api/auth/me/").json())
        product = make_product(stock=5)
        print("   GET /api/cart/ ->", client.get("/api/cart/").json())
        print("   POST /api/cart/add/ ->", add_to_cart(client, product, quantity=2).json())
        print("   GET /api/cart/ ->", client.get("/api/cart/").json())
        created = client.post(
            "/api/orders/create/",
            {
                "customer_name": "Ahmed Ali",
                "customer_phone": "01012345678",
                "shipping_street": "12 Tahrir St",
                "shipping_city": "Cairo",
                "shipping_country": "Egypt",
            },
            format="json",
        )
        print("   POST /api/orders/create/ ->", created.status_code)
        import json

        print(json.dumps(created.json(), indent=2, default=str))
        print("   GET /api/cart/ after checkout ->", client.get("/api/cart/").json())
        refreshed = APIClient().post("/api/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json").json()
        print("   POST /api/auth/token/refresh/ keys ->", list(refreshed.keys()))
        assert User.objects.count() == 1
