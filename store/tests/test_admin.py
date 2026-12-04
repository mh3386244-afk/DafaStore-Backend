import re
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient

from store.models import Product
from store.tests.utils import PASSWORD, add_to_cart, color, jwt_client, login, make_product, make_user

User = get_user_model()
ADMIN_PASSWORD = "AdminPass123!"
ADD_DATA = {
    "email": "made-in-admin@example.com",
    "full_name": "Made In Admin",
    "phone": "",
    "role": "customer",
    "password1": PASSWORD,
    "password2": PASSWORD,
    "is_active": "on",
    "_save": "Save",
}


def _input_value(html, name):
    for tag in re.findall(r"<input[^>]*>", html):
        if f'name="{name}"' in tag:
            match = re.search(r'value="([^"]*)"', tag)
            return match.group(1) if match else None
    return None


def _input_names(html):
    return re.findall(r'<input[^>]*name="([^"]+)"', html)


def _create_superuser(email):
    """Mirror what a developer types into ``python manage.py createsuperuser``."""
    with mock.patch("getpass.getpass", return_value=ADMIN_PASSWORD):
        call_command(
            "createsuperuser",
            interactive=True,
            email=email,
            full_name="Site Admin",
            stdout=StringIO(),
        )
    # The typed email may be normalised before storage, so look the user up
    # independently of the email value.
    return User.objects.filter(is_superuser=True).order_by("-pk").first()


class DjangoAdminUserTests(TestCase):
    """``User`` is registered with a custom ``UserAdmin`` subclass."""

    def setUp(self):
        self.superuser = _create_superuser("admin@example.com")
        self.client = Client()
        self.client.force_login(self.superuser)

    def _post(self, url, data):
        resp = self.client.post(url, data)
        if resp.status_code != 302:
            context = getattr(resp, "context", None)
            if context and "adminform" in context:
                print("   admin form errors:", dict(context["adminform"].form.errors))
        return resp

    def _change_data(self, user, html, **overrides):
        return {
            "email": user.email,
            "full_name": user.full_name,
            "phone": "",
            "role": user.role,
            "is_active": "on",
            "date_joined_0": _input_value(html, "date_joined_0"),
            "date_joined_1": _input_value(html, "date_joined_1"),
            "_save": "Save",
            **overrides,
        }

    def test_createsuperuser_command_works(self):
        boss = self.superuser
        self.assertEqual(boss.role, "admin")
        self.assertTrue(boss.is_staff)
        self.assertTrue(boss.check_password(ADMIN_PASSWORD))
        resp = login(APIClient(), "admin@example.com", ADMIN_PASSWORD)
        self.assertEqual(resp.status_code, 200, resp.content)
        print("   createsuperuser -> role:", boss.role, "| staff:", boss.is_staff, "| API login:", resp.status_code)

    def test_createsuperuser_with_capitalised_email(self):
        boss = _create_superuser("Owner@DavaStore.com")
        print("   typed: Owner@DavaStore.com | stored in DB:", boss.email)
        resp = login(APIClient(), "owner@davastore.com", ADMIN_PASSWORD)
        print("   API login with lower-cased email ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 200, "admin created with capital letters in the email cannot log in via the API")

    def test_user_added_in_django_admin_can_login_via_api(self):
        resp = self._post("/admin/store/user/add/", dict(ADD_DATA))
        self.assertEqual(resp.status_code, 302, f"admin add returned {resp.status_code}")
        user = User.objects.get(email=ADD_DATA["email"])
        print("   value stored in password column:", user.password[:31], "...")
        resp = login(APIClient(), ADD_DATA["email"])
        print("   API login for that user ->", resp.status_code, resp.json())
        self.assertTrue(user.check_password(PASSWORD), "password saved through Django admin is not a valid hash")
        self.assertEqual(resp.status_code, 200, f"API login after admin creation: {resp.status_code} {resp.content}")

    def test_admin_add_form_rejects_mismatched_passwords(self):
        resp = self._post("/admin/store/user/add/", {**ADD_DATA, "password2": "Different123!"})
        self.assertEqual(resp.status_code, 200, "form should be re-displayed")
        self.assertEqual(User.objects.filter(email=ADD_DATA["email"]).count(), 0)

    def test_admin_add_form_rejects_weak_password(self):
        resp = self._post("/admin/store/user/add/", {**ADD_DATA, "password1": "1", "password2": "1"})
        print("   admin add with password '1' ->", resp.status_code)
        if resp.status_code == 302:
            print("   stored user can log in with '1':", login(APIClient(), ADD_DATA["email"], "1").status_code == 200)
        self.assertEqual(resp.status_code, 200, "a one-character password was accepted in Django admin")
        self.assertEqual(User.objects.filter(email=ADD_DATA["email"]).count(), 0)

    def test_saving_user_in_django_admin_keeps_password(self):
        user = make_user(email="changed@example.com")
        self.assertEqual(login(APIClient(), user.email).status_code, 200)
        url = f"/admin/store/user/{user.id}/change/"
        html = self.client.get(url).content.decode()
        resp = self._post(url, self._change_data(user, html))
        self.assertEqual(resp.status_code, 302, f"admin change returned {resp.status_code}")
        user.refresh_from_db()
        print("   value stored in password column:", user.password[:31], "...")
        self.assertTrue(user.check_password(PASSWORD), "saving the user in Django admin destroyed the password hash")
        self.assertEqual(login(APIClient(), user.email).status_code, 200)

    def test_admin_password_change_form(self):
        user = make_user(email="reset@example.com")
        url = f"/admin/store/user/{user.id}/password/"
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        names = _input_names(page.content.decode())
        # Real controls of that page: radio usable_password=true/false and the
        # "set-password" submit button.
        resp = self.client.post(url, {"password1": "1", "password2": "1", "set-password": "Change password"})
        self.assertEqual(resp.status_code, 200, "a one-character password was accepted on the admin password page")
        print("   weak password on password page ->", resp.status_code, dict(resp.context["form"].errors))

        resp = self.client.post(url, {"password1": "NewPass123!", "password2": "Different123!", "set-password": "Change password"})
        self.assertEqual(resp.status_code, 200)
        print("   mismatch on password page ->", dict(resp.context["form"].errors))

        resp = self.client.post(url, {"usable_password": "true", "password1": "NewPass123!", "password2": "NewPass123!", "set-password": "Change password"})
        self.assertEqual(resp.status_code, 302, dict(resp.context["form"].errors) if resp.status_code == 200 else "")
        print("   password form inputs:", names, "| valid POST ->", resp.status_code)
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewPass123!"))
        self.assertEqual(login(APIClient(), user.email, "NewPass123!").status_code, 200)

    def test_user_added_in_admin_with_capitalised_email_can_login(self):
        resp = self._post("/admin/store/user/add/", {**ADD_DATA, "email": "Made.In@Example.COM"})
        self.assertEqual(resp.status_code, 302, f"admin add returned {resp.status_code}")
        user = User.objects.get(full_name="Made In Admin")
        print("   typed in admin: Made.In@Example.COM | stored in DB:", user.email)
        resp = login(APIClient(), "made.in@example.com")
        print("   API login with lower-cased email ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 200, "a user added in Django admin with capitals in the email cannot log in via the API")

    def test_email_edited_in_admin_with_capitals_can_login(self):
        user = make_user(email="edited@example.com")
        url = f"/admin/store/user/{user.id}/change/"
        html = self.client.get(url).content.decode()
        resp = self._post(url, self._change_data(user, html, email="Edited@Example.com"))
        self.assertEqual(resp.status_code, 302, f"admin change returned {resp.status_code}")
        user.refresh_from_db()
        print("   typed in admin: Edited@Example.com | stored in DB:", user.email)
        resp = login(APIClient(), "edited@example.com")
        print("   API login with lower-cased email ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 200, "after editing the email with capitals in Django admin the user cannot log in via the API")

    def test_admin_pages_load(self):
        target = make_user(email="listed@example.com")
        pages = [
            "/admin/",
            "/admin/store/user/",
            "/admin/store/user/add/",
            f"/admin/store/user/{target.id}/change/",
            f"/admin/store/user/{target.id}/password/",
            "/admin/store/product/",
            "/admin/store/product/add/",
            "/admin/store/cart/",
            "/admin/store/cartitem/",
            "/admin/store/cartitem/add/",
            "/admin/store/order/",
            "/admin/store/order/add/",
            "/admin/store/orderitem/",
            "/admin/store/orderitem/add/",
        ]
        for url in pages:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"{url} -> {resp.status_code}")
        print(f"   all {len(pages)} admin pages loaded with HTTP 200")


class ProductAdminTests(TestCase):
    """Sizes / colors typed in Django admin must obey the same rules as the API."""

    def setUp(self):
        self.client = Client()
        self.client.force_login(_create_superuser("admin@example.com"))

    def _add(self, **data):
        payload = {"name": "P", "description": "", "image_url": "", "price": "10.00", "stock_quantity": "5", **data}
        return self.client.post("/admin/store/product/add/", payload)

    def _errors(self, resp, field):
        self.assertEqual(resp.status_code, 200, f"expected the form to be displayed again, got {resp.status_code}")
        return dict(resp.context["adminform"].form.errors).get(field)

    def test_valid_product_is_saved(self):
        resp = self._add(sizes='["S", "M"]', colors='[{"name": "Red", "code": "#FF0000"}]')
        self.assertEqual(resp.status_code, 302, dict(resp.context["adminform"].form.errors) if resp.status_code == 200 else "")
        product = Product.objects.get(name="P")
        self.assertEqual((product.sizes, product.colors), (["S", "M"], [color("Red", "#FF0000")]))

    def test_cleared_sizes_or_colors_are_saved_as_empty_lists(self):
        for field in ("sizes", "colors"):
            Product.objects.all().delete()
            try:
                resp = self._add(**{field: ""})
            except Exception as exc:  # noqa: BLE001
                self.fail(f"clearing {field} in the admin crashed: {type(exc).__name__}: {exc}")
            self.assertEqual(resp.status_code, 302, f"clearing {field} -> {resp.status_code}")
            self.assertEqual(getattr(Product.objects.get(name="P"), field), [])

    def test_invalid_sizes_and_colors_are_rejected_with_a_message(self):
        cases = [
            ("plain text", {"sizes": "S, M, L"}),
            ("numbers", {"sizes": "[1, 2]"}),
            ("a string", {"sizes": '"S, M"'}),
            ("duplicates", {"sizes": '["S", "S"]'}),
            ("too long", {"sizes": '["' + "X" * 30 + '"]'}),
            ("plain strings instead of objects", {"colors": '["Black", "White"]'}),
            ("missing code", {"colors": '[{"name": "Black"}]'}),
            ("not a hex code", {"colors": '[{"name": "Black", "code": "black"}]'}),
            ("duplicate name", {"colors": '[{"name": "Black", "code": "#000000"}, {"name": "Black", "code": "#111111"}]'}),
            ("too long name", {"colors": '[{"name": "' + "X" * 31 + '", "code": "#000000"}]'}),
        ]
        for label, data in cases:
            resp = self._add(**data)
            field = next(iter(data))
            print(f"   {label}: {data[field]!r} ->", self._errors(resp, field))
            self.assertEqual(Product.objects.count(), 0, f"{label} was accepted")

    def test_editing_product_can_clear_variants(self):
        product = make_product()
        resp = self.client.post(
            f"/admin/store/product/{product.id}/change/",
            {"name": product.name, "description": "", "image_url": "", "price": "19.99", "sizes": "", "colors": "", "stock_quantity": "10"},
        )
        self.assertEqual(resp.status_code, 302, dict(resp.context["adminform"].form.errors) if resp.status_code == 200 else "")
        product.refresh_from_db()
        self.assertEqual((product.sizes, product.colors), ([], []))

    def test_product_added_in_admin_works_with_the_api(self):
        self.assertEqual(
            self._add(
                sizes='["S", "M", "L"]',
                colors='[{"name": "Red", "code": "#FF0000"}, {"name": "Blue", "code": "#0000FF"}]',
            ).status_code,
            302,
        )
        product = Product.objects.get(name="P")
        resp = add_to_cart(jwt_client(make_user()), product, quantity=1, size="M", color="Red")
        self.assertEqual(resp.status_code, 201, resp.content)

    def _temp_media(self):
        media = tempfile.TemporaryDirectory()
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(media.cleanup)
        return Path(media.name)

    def _add_with_photo(self, filename, content, content_type):
        return self.client.post(
            "/admin/store/product/add/",
            {
                "name": "P",
                "description": "",
                "image_url": "",
                "price": "10.00",
                "sizes": '["M"]',
                "colors": '[{"name": "Black", "code": "#000000"}]',
                "stock_quantity": "5",
                "image": SimpleUploadedFile(filename, content, content_type=content_type),
            },
        )

    def test_uploading_a_photo_sets_the_product_image(self):
        media = self._temp_media()
        resp = self._add_with_photo("My Photo.JPG", b"jpeg bytes", "image/jpeg")
        self.assertEqual(resp.status_code, 302, dict(resp.context["adminform"].form.errors) if resp.status_code == 200 else "")
        product = Product.objects.get(name="P")
        self.assertEqual(product.image_url, "/media/products/my-photo.jpg")
        self.assertEqual((media / "products" / "my-photo.jpg").read_bytes(), b"jpeg bytes")
        print("   uploaded ->", product.image_url)

    def test_uploading_an_unsupported_file_is_rejected(self):
        media = self._temp_media()
        resp = self._add_with_photo("notes.txt", b"hello", "text/plain")
        self._errors(resp, "image")
        self.assertEqual(Product.objects.count(), 0)
        self.assertEqual(list(media.iterdir()), [])
        print("   .txt upload ->", dict(resp.context["adminform"].form.errors))

    def test_project_image_can_be_typed_as_a_path(self):
        self._temp_media()
        default_storage.save("products/photo.jpg", ContentFile(b"x"))
        resp = self._add(image_url="/media/products/photo.jpg")
        self.assertEqual(resp.status_code, 302, dict(resp.context["adminform"].form.errors) if resp.status_code == 200 else "")
        self.assertEqual(Product.objects.get(name="P").image_url, "/media/products/photo.jpg")

    def test_missing_project_image_path_is_rejected(self):
        self._temp_media()
        resp = self._add(image_url="/media/products/missing.jpg")
        self.assertEqual(self._errors(resp, "image_url"), ["This file does not exist in the project's media folder."])
        self.assertEqual(Product.objects.count(), 0)
