import tempfile
from decimal import Decimal
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from store.models import CartItem, Product
from store.tests.utils import (
    add_to_cart,
    color,
    create_order,
    jwt_client,
    make_product,
    make_user,
)

PALETTE = [
    color("Black", "#000000"),
    color("White", "#FFFFFF"),
    color("Red", "#FF0000"),
    color("Blue", "#0000FF"),
    color("Gray", "#808080"),
    color("Beige", "#F5F5DC"),
    color("Brown", "#8B4513"),
    color("Green", "#008000"),
]


class ProductAccessTests(TestCase):
    def setUp(self):
        self.anon = APIClient()
        self.customer = jwt_client(make_user(email="customer@example.com"))
        self.admin = jwt_client(make_user(email="admin@example.com", role="admin"))
        self.product = make_product()

    def test_anyone_can_list_products(self):
        for who, client in (("anonymous", self.anon), ("customer", self.customer), ("admin", self.admin)):
            resp = client.get("/api/products/")
            self.assertEqual(resp.status_code, 200, f"{who}: {resp.content}")
            self.assertIsInstance(resp.data, list, "response should be a bare list")
        print("   GET /api/products/ ->", self.anon.get("/api/products/").json())

    def test_anyone_can_read_product_detail(self):
        resp = self.anon.get(f"/api/products/{self.product.id}/")
        self.assertEqual(resp.status_code, 200)
        print("   GET /api/products/<id>/ ->", resp.json())

    def test_unknown_product_is_404(self):
        self.assertEqual(self.anon.get("/api/products/999999/").status_code, 404)
        self.assertEqual(self.anon.get("/api/products/abc/").status_code, 404)

    def test_anonymous_cannot_create_product(self):
        resp = self.anon.post("/api/products/", {"name": "X", "price": "1.00"}, format="json")
        print("   anonymous POST ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 401)

    def test_customer_cannot_change_products(self):
        url = f"/api/products/{self.product.id}/"
        create = self.customer.post("/api/products/", {"name": "X", "price": "1.00"}, format="json")
        patch = self.customer.patch(url, {"price": "1.00"}, format="json")
        delete = self.customer.delete(url)
        self.assertEqual(create.status_code, 403, create.content)
        self.assertEqual(patch.status_code, 403, patch.content)
        self.assertEqual(delete.status_code, 403, delete.content)
        print("   customer POST/PATCH/DELETE ->", create.status_code, patch.status_code, delete.status_code, create.json())

    def test_admin_can_create_product_with_json_numbers(self):
        payload = {
            "name": "Cap",
            "description": "Black cap",
            "price": 15.5,
            "image_url": "https://example.com/cap.png",
            "sizes": ["S"],
            "colors": [color("Black", "#000000")],
            "stock_quantity": 3,
        }
        resp = self.admin.post("/api/products/", payload, format="json")
        print("   POST /api/products/ (admin, numeric price) ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 201, resp.content)

    def test_admin_can_create_product_with_string_price(self):
        payload = {"name": "Belt", "price": "15.50", "stock_quantity": 1}
        resp = self.admin.post("/api/products/", payload, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)

    def test_admin_can_create_product_without_variants(self):
        resp = self.admin.post("/api/products/", {"name": "Sock", "price": "2.50", "stock_quantity": 4}, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)
        print("   no sizes/colors sent ->", resp.json())

    def test_product_colors_are_returned_with_their_codes(self):
        resp = self.admin.post(
            "/api/products/",
            {"name": "Hoodie", "price": "549.00", "stock_quantity": 10, "sizes": ["M", "L", "XL", "XXL"], "colors": PALETTE},
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.data["sizes"], ["M", "L", "XL", "XXL"])
        self.assertEqual(resp.data["colors"], PALETTE)
        print("   sizes ->", resp.data["sizes"])
        print("   colors ->", resp.data["colors"])

    def test_admin_can_patch_and_put_product(self):
        url = f"/api/products/{self.product.id}/"
        patch = self.admin.patch(url, {"price": "25.00", "stock_quantity": 7}, format="json")
        self.assertEqual(patch.status_code, 200, patch.content)
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, 25)
        self.assertEqual(self.product.stock_quantity, 7)
        put = self.admin.put(
            url,
            {"name": "T-Shirt v2", "price": "30.00", "stock_quantity": 7, "sizes": ["S"], "colors": [color("Red", "#FF0000")]},
            format="json",
        )
        self.assertEqual(put.status_code, 200, put.content)
        print("   PUT body:", put.json())

    def test_admin_cannot_set_invalid_values(self):
        cases = [
            {"price": "-1"},
            {"price": "abc"},
            {"price": "19.999"},
            {"stock_quantity": -1},
            {"stock_quantity": "x"},
            {"stock_quantity": 2.5},
            {"name": ""},
            {"image_url": "not-a-url"},
            {"price": "12345678999"},
        ]
        for case in cases:
            resp = self.admin.post("/api/products/", {"name": "X", "price": "1.00", **case}, format="json")
            self.assertEqual(resp.status_code, 400, f"{case} -> {resp.content}")
            print("  ", case, "->", resp.json())

    def test_admin_cannot_store_invalid_sizes(self):
        cases = [
            {"sizes": "S"},
            {"sizes": [1, 2]},
            {"sizes": ""},
            {"sizes": 0},
            {"sizes": "S,M"},
            {"sizes": [""]},
            {"sizes": ["  "]},
            {"sizes": ["X" * 21]},
            {"sizes": [["S"]]},
            {"sizes": ["S", "S"]},
            {"sizes": None},
        ]
        for case in cases:
            resp = self.admin.post("/api/products/", {"name": "X", "price": "1.00", **case}, format="json")
            self.assertEqual(resp.status_code, 400, f"{case} was stored: {resp.content}")
            print("  ", case, "->", resp.json())

    def test_admin_cannot_store_invalid_colors(self):
        cases = [
            {"colors": "Black"},                      # a string
            {"colors": ["Black", "White"]},           # plain strings instead of objects
            {"colors": [1, 2]},
            {"colors": {"k": "v"}},
            {"colors": ""},
            {"colors": 0},
            {"colors": [{"name": "Black"}]},                                   # missing code
            {"colors": [{"code": "#000000"}]},                                  # missing name
            {"colors": [{"name": "Black", "code": "black"}]},                   # not hex
            {"colors": [{"name": "Black", "code": "#00000G"}]},
            {"colors": [{"name": "Black", "code": 0}]},
            {"colors": [{"name": "Black", "code": "#000000", "id": 1}]},        # extra key
            {"colors": [{"name": 5, "code": "#000000"}]},
            {"colors": [{"name": "", "code": "#000000"}]},
            {"colors": [{"name": "X" * 31, "code": "#000000"}]},
            {"colors": [color("Black", "#000000"), color("Black", "#111111")]},  # duplicate name
            {"colors": None},
        ]
        for case in cases:
            resp = self.admin.post("/api/products/", {"name": "X", "price": "1.00", **case}, format="json")
            self.assertEqual(resp.status_code, 400, f"{case} was stored: {resp.content}")
            print("  ", case, "->", resp.json())

    def test_sizes_and_colors_are_trimmed_and_normalised(self):
        payload = {
            "name": "X",
            "price": "1.00",
            "sizes": [" S ", "M"],
            "colors": [{"name": " Black", "code": "#0a0b0c"}],
        }
        resp = self.admin.post("/api/products/", payload, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)
        print("   trimmed ->", resp.json()["sizes"], resp.json()["colors"])
        self.assertEqual(resp.json()["sizes"], ["S", "M"])
        self.assertEqual(resp.json()["colors"], [color("Black", "#0A0B0C")])

    def test_duplicate_sizes_and_colors_are_rejected(self):
        for case in ({"sizes": ["S", "S"]}, {"colors": [color("Red", "#FF0000"), color("Red", "#FF0000")]}):
            resp = self.admin.post("/api/products/", {"name": "X", "price": "1.00", **case}, format="json")
            self.assertEqual(resp.status_code, 400, f"{case} was stored: {resp.content}")
            print("  ", case, "->", resp.json())

    def test_probe_zero_price(self):
        resp = self.admin.post("/api/products/", {"name": "Free", "price": "0", "stock_quantity": 1}, format="json")
        print("   price=0 ->", resp.status_code)

    def test_admin_can_delete_product(self):
        resp = self.admin.delete(f"/api/products/{self.product.id}/")
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(Product.objects.filter(pk=self.product.id).exists())

    def test_admin_cannot_delete_product_that_was_ordered(self):
        add_to_cart(self.customer, self.product)
        self.assertEqual(create_order(self.customer).status_code, 201)
        resp = self.admin.delete(f"/api/products/{self.product.id}/")
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   delete ordered product ->", resp.json())
        self.assertTrue(Product.objects.filter(pk=self.product.id).exists())

    def test_deleting_product_removes_it_from_carts(self):
        item = add_to_cart(self.customer, self.product)
        self.assertEqual(item.status_code, 201)
        self.admin.delete(f"/api/products/{self.product.id}/")
        self.assertEqual(CartItem.objects.count(), 0)
        cart = self.customer.get("/api/cart/")
        print("   cart after product deletion ->", cart.json())


class ProductImageTests(TestCase):
    """Product images are either project files (/media/...) or full links."""

    def setUp(self):
        self.admin = jwt_client(make_user(email="admin@example.com", role="admin"))
        media = tempfile.TemporaryDirectory()
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(media.cleanup)
        self.media = Path(media.name)
        default_storage.save("products/photo.jpg", ContentFile(b"not a real image"))

    def _create(self, image_url):
        return self.admin.post("/api/products/", {"name": "Hoodie", "price": "10.00", "image_url": image_url}, format="json")

    def test_project_file_is_stored_as_a_path_and_sent_as_a_full_link(self):
        resp = self._create("/media/products/photo.jpg")
        self.assertEqual(resp.status_code, 201, resp.content)
        # Stored without a host, so the same data works on any domain.
        self.assertEqual(Product.objects.get().image_url, "/media/products/photo.jpg")
        # The API always answers with a full link that the frontend can use directly.
        self.assertEqual(resp.data["image_url"], "http://testserver/media/products/photo.jpg")
        listed = APIClient().get("/api/products/").data
        self.assertEqual(listed[0]["image_url"], "http://testserver/media/products/photo.jpg")
        print("   image_url ->", listed[0]["image_url"])

    def test_missing_project_file_is_rejected(self):
        resp = self._create("/media/products/missing.jpg")
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   missing file ->", resp.json())

    def test_external_link_is_kept_as_is(self):
        resp = self._create("  https://example.com/photo.png  ")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.data["image_url"], "https://example.com/photo.png")

    def test_invalid_link_is_rejected(self):
        resp = self._create("not a url")
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   invalid ->", resp.json())
        self.assertEqual(resp.json()["image_url"], ["Enter a valid URL."])

    def test_image_is_optional(self):
        self.assertEqual(self._create("").status_code, 201)
        product = self.admin.post("/api/products/", {"name": "No image", "price": "1.00"}, format="json")
        self.assertEqual(product.status_code, 201, product.content)
        self.assertEqual(product.data["image_url"], "")
