from django.test import TestCase
from rest_framework.test import APIClient

from store.models import User
from store.tests.utils import jwt_client, login, make_user, register


class RegisterTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_register_success_returns_tokens_and_creates_customer(self):
        resp = register(self.client, phone="01012345678")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)
        self.assertNotIn("password", resp.data)
        user = User.objects.get(email="new@example.com")
        self.assertEqual(user.role, "customer")
        self.assertEqual(user.phone, "01012345678")
        self.assertTrue(user.check_password("StrongPass123!"))
        print("   201 body keys:", list(resp.json().keys()))

    def test_register_cannot_escalate_privileges(self):
        resp = register(self.client, role="admin", is_staff=True, is_superuser=True)
        self.assertEqual(resp.status_code, 201, resp.content)
        user = User.objects.get(email="new@example.com")
        self.assertEqual(user.role, "customer")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_register_rejects_duplicate_email(self):
        self.assertEqual(register(self.client).status_code, 201)
        same = register(self.client)
        other_case = register(self.client, email="NEW@example.com")
        self.assertEqual(same.status_code, 400, same.content)
        self.assertEqual(other_case.status_code, 400, other_case.content)
        print("   duplicate (same case):", same.json())
        print("   duplicate (other case):", other_case.json())
        self.assertEqual(User.objects.filter(email__iexact="new@example.com").count(), 1)

    def test_register_rejects_empty_body(self):
        resp = self.client.post("/api/auth/register/", {}, format="json")
        self.assertEqual(resp.status_code, 400)
        print("   empty body:", resp.json())

    def test_register_rejects_mismatched_passwords(self):
        resp = register(self.client, confirm_password="Different123!")
        self.assertEqual(resp.status_code, 400)
        print("   mismatch:", resp.json())

    def test_register_rejects_weak_passwords(self):
        for pw in ("12345678", "password", "abc12"):
            resp = register(self.client, password=pw, confirm_password=pw)
            self.assertEqual(resp.status_code, 400, f"{pw} was accepted")
            print(f"   password={pw!r}:", resp.json())

    def test_register_rejects_short_name(self):
        resp = register(self.client, full_name="Ab")
        self.assertEqual(resp.status_code, 400)
        print("   short name:", resp.json())

    def test_register_rejects_invalid_phone(self):
        resp = register(self.client, phone="12345")
        self.assertEqual(resp.status_code, 400)
        resp = register(self.client, phone="۰۱۰۱۲۳۴۵۶۷۸")
        print("   phone with non-ASCII digits ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 400)
        print("   bad phone:", resp.json())

    def test_register_phone_is_optional(self):
        self.assertEqual(register(self.client).status_code, 201)
        self.assertEqual(register(self.client, email="two@example.com", phone="").status_code, 201)

    def test_register_normalizes_email(self):
        resp = register(self.client, email="  Mixed@EXAMPLE.com ")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertTrue(User.objects.filter(email="mixed@example.com").exists())


class LoginTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        make_user(email="user@example.com")

    def test_login_success(self):
        resp = login(self.client, "user@example.com")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)
        print("   200 body keys:", list(resp.json().keys()))

    def test_login_email_is_case_insensitive(self):
        resp = login(self.client, "  USER@Example.COM ")
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_login_wrong_password(self):
        resp = login(self.client, "user@example.com", "WrongPass123!")
        self.assertEqual(resp.status_code, 401)
        print("   wrong password:", resp.status_code, resp.json())

    def test_login_unknown_email(self):
        resp = login(self.client, "nobody@example.com")
        self.assertEqual(resp.status_code, 401)

    def test_login_inactive_user(self):
        User.objects.update(is_active=False)
        resp = login(self.client, "user@example.com")
        self.assertEqual(resp.status_code, 401)

    def test_login_missing_or_invalid_fields(self):
        cases = [
            {},
            {"email": "user@example.com"},
            {"password": "StrongPass123!"},
            {"email": 123, "password": "x"},
            {"email": "user@example.com", "password": ""},
            {"email": "   ", "password": "x"},
        ]
        for payload in cases:
            resp = self.client.post("/api/auth/login/", payload, format="json")
            self.assertEqual(resp.status_code, 400, f"{payload} -> {resp.content}")
            print("  ", payload, "->", resp.json())

    def test_login_malformed_json(self):
        resp = self.client.post("/api/auth/login/", data=b"{not json", content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        print("   malformed JSON:", resp.json())


class TokenTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = make_user(email="user@example.com")
        self.tokens = login(self.client, "user@example.com").json()
        self.access = self.tokens["access"]

    def test_bearer_token_is_accepted_on_protected_endpoint(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access}")
        resp = self.client.get("/api/cart/")
        self.assertEqual(resp.status_code, 200, f"Bearer JWT was rejected: HTTP {resp.status_code} {resp.content}")
        self.assertEqual(resp.wsgi_request.user.pk, self.user.pk)

    def test_token_returned_by_register_is_accepted(self):
        api = APIClient()
        tokens = register(api).json()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(api.get("/api/cart/").status_code, 200)

    def test_anonymous_gets_401_with_bearer_challenge(self):
        checks = [
            ("get", "/api/cart/"),
            ("get", "/api/orders/"),
            ("get", "/api/auth/me/"),
            ("post", "/api/orders/create/"),
            ("post", "/api/products/"),
            ("patch", "/api/products/1/"),
        ]
        for method, url in checks:
            resp = self.client.get(url) if method == "get" else getattr(self.client, method)(url, {}, format="json")
            print(f"   {method.upper():5} {url} (anonymous) ->", resp.status_code, resp.json())
            self.assertEqual(resp.status_code, 401, f"{method} {url} -> {resp.status_code}")
            self.assertTrue(resp.get("WWW-Authenticate", "").startswith("Bearer"))

    def test_garbage_token_is_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not.a.token")
        resp = self.client.get("/api/cart/")
        print("   garbage Bearer ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 401)

    def test_refresh_endpoint_returns_new_access_token(self):
        resp = self.client.post("/api/auth/token/refresh/", {"refresh": self.tokens["refresh"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        print("   POST /api/auth/token/refresh/ ->", resp.status_code, "keys:", list(resp.json().keys()))
        self.assertIn("access", resp.data)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        me = api.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200, me.content)

    def test_refresh_rejects_invalid_refresh_token(self):
        for payload, expected in (({}, 400), ({"refresh": "garbage"}, 401), ({"refresh": self.access}, 401)):
            resp = self.client.post("/api/auth/token/refresh/", payload, format="json")
            print("   refresh with", list(payload) or "empty body", "->", resp.status_code, resp.json())
            self.assertEqual(resp.status_code, expected, f"{payload} -> {resp.status_code} {resp.content}")

    def test_probe_token_lifetime(self):
        from rest_framework_simplejwt.settings import api_settings

        print("   ACCESS_TOKEN_LIFETIME:", api_settings.ACCESS_TOKEN_LIFETIME)
        print("   REFRESH_TOKEN_LIFETIME:", api_settings.REFRESH_TOKEN_LIFETIME)

    def test_probe_effective_drf_settings(self):
        from rest_framework.settings import api_settings

        print("   DEFAULT_AUTHENTICATION_CLASSES:", [getattr(c, "__name__", c) for c in api_settings.DEFAULT_AUTHENTICATION_CLASSES])
        print("   DEFAULT_PAGINATION_CLASS:", api_settings.DEFAULT_PAGINATION_CLASS)


class CurrentUserTests(TestCase):
    def test_me_returns_profile(self):
        user = make_user(email="user@example.com")
        resp = jwt_client(user).get("/api/auth/me/")
        self.assertEqual(resp.status_code, 200, resp.content)
        print("   GET /api/auth/me/ ->", resp.json())
        self.assertEqual(resp.data, {"id": user.id, "full_name": "Test User", "email": "user@example.com", "role": "customer"})

    def test_me_reports_admin_role(self):
        resp = jwt_client(make_user(email="admin@example.com", role="admin")).get("/api/auth/me/")
        self.assertEqual(resp.data["role"], "admin")

    def test_me_requires_authentication(self):
        self.assertEqual(APIClient().get("/api/auth/me/").status_code, 401)

    def test_me_is_read_only(self):
        resp = jwt_client(make_user()).post("/api/auth/me/", {"role": "admin"}, format="json")
        print("   POST /api/auth/me/ ->", resp.status_code)
        self.assertEqual(resp.status_code, 405)
