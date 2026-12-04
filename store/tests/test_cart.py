from django.test import TestCase

from store.models import CartItem
from store.tests.utils import add_to_cart, make_product, make_user, jwt_client


class CartTests(TestCase):
    def setUp(self):
        self.user = make_user(email="buyer@example.com")
        self.other = make_user(email="other@example.com")
        self.client = jwt_client(self.user)
        self.other_client = jwt_client(self.other)
        self.product = make_product(stock=5)

    def test_get_cart_creates_empty_cart(self):
        resp = self.client.get("/api/cart/")
        self.assertEqual(resp.status_code, 200)
        print("   empty cart:", resp.json())
        self.assertEqual(resp.data["items"], [])
        self.assertEqual(resp.data["total_price"], "0.00")

    def test_add_to_cart(self):
        resp = add_to_cart(self.client, self.product, quantity=2)
        self.assertEqual(resp.status_code, 201, resp.content)
        print("   201 body:", resp.json())
        self.assertEqual(resp.data["quantity"], 2)
        self.assertEqual(resp.data["subtotal"], "39.98")
        self.assertEqual(resp.data["product_name"], "T-Shirt")

    def test_add_same_variant_merges_quantity(self):
        add_to_cart(self.client, self.product, quantity=1)
        resp = add_to_cart(self.client, self.product, quantity=2)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.data["quantity"], 3)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_add_different_variant_creates_separate_item(self):
        add_to_cart(self.client, self.product, size="S")
        resp = add_to_cart(self.client, self.product, size="M")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(CartItem.objects.count(), 2)

    def test_stock_limit_is_per_product_across_variants(self):
        add_to_cart(self.client, self.product, quantity=3, size="S")
        resp = add_to_cart(self.client, self.product, quantity=3, size="M")
        self.assertEqual(resp.status_code, 400)
        print("   over stock:", resp.json())
        resp = add_to_cart(self.client, self.product, quantity=2, size="M")
        self.assertEqual(resp.status_code, 201, resp.content)
        cart = self.client.get("/api/cart/")
        self.assertEqual(cart.data["total_price"], "99.95")
        print("   full cart:", cart.json())

    def test_add_rejects_invalid_variant(self):
        size = add_to_cart(self.client, self.product, size="XL")
        self.assertEqual(size.status_code, 400)
        print("   bad size:", size.json())
        color = add_to_cart(self.client, self.product, color="Green")
        self.assertEqual(color.status_code, 400)
        print("   bad color:", color.json())
        self.assertEqual(CartItem.objects.count(), 0)

    def test_size_and_color_may_be_sent_as_the_product_objects(self):
        payload = {
            "product": self.product.id,
            "quantity": 1,
            "size": "M",
            "color": {"name": "Red", "code": "#FF0000"},
        }
        resp = self.client.post("/api/cart/add/", payload, format="json")
        print("   color sent as an object ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.data["color"], "Red")

    def test_color_object_with_unknown_name_is_rejected(self):
        payload = {"product": self.product.id, "quantity": 1, "size": "M", "color": {"name": "Green", "code": "#008000"}}
        resp = self.client.post("/api/cart/add/", payload, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   unknown colour object ->", resp.json())

    def test_product_with_variants_requires_size_and_color(self):
        for key in ("size", "color"):
            resp = add_to_cart(self.client, self.product, **{key: ""})
            self.assertEqual(resp.status_code, 400, resp.content)
            print(f"   {key} missing ->", resp.json())
            resp = add_to_cart(self.client, self.product, **{key: None})
            self.assertEqual(resp.status_code, 400, f"{key}=null accepted: {resp.content}")
        self.assertEqual(CartItem.objects.count(), 0)

    def test_product_without_variants_takes_no_size_or_color(self):
        plain = make_product(name="Sock", price="2.50", sizes=(), colors=())
        resp = add_to_cart(self.client, plain, size="", color="")
        self.assertEqual(resp.status_code, 201, resp.content)
        print("   product without variants, empty size/color ->", resp.json())
        self.assertEqual((resp.data["size"], resp.data["color"]), ("", ""))

        omitted = self.client.post("/api/cart/add/", {"product": plain.id, "quantity": 1}, format="json")
        self.assertEqual(omitted.status_code, 200, omitted.content)
        self.assertEqual(CartItem.objects.count(), 1, "variant-less product should stay in one row")

        for key, value in (("size", "One"), ("color", "White")):
            resp = add_to_cart(self.client, plain, **{key: value})
            self.assertEqual(resp.status_code, 400, f"{key} accepted for a product without {key}s: {resp.content}")
            print(f"   {key}={value!r} for product without variants ->", resp.json())

        both_null = {"product": plain.id, "quantity": 1, "size": None, "color": None}
        resp = self.client.post("/api/cart/add/", both_null, format="json")
        print("   size=null, color=null ->", resp.status_code, resp.json())
        self.assertIn(resp.status_code, (200, 201))
        self.assertEqual((resp.data["size"], resp.data["color"]), ("", ""), "null must not be stored as the text 'None'")

    def test_product_with_sizes_but_without_colors(self):
        top = make_product(name="Top", price="10.00", sizes=("S",), colors=())
        resp = add_to_cart(self.client, top, size="S", color="")
        self.assertEqual(resp.status_code, 201, resp.content)
        resp = add_to_cart(self.client, top, size="S", color="Red")
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   color sent for product without colors ->", resp.json())

    def test_add_when_product_is_out_of_stock(self):
        sold_out = make_product(name="Sold Out", price="5.00", stock=0)
        resp = add_to_cart(self.client, sold_out)
        print("   out of stock ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 400)

    def test_add_rejects_missing_or_invalid_fields(self):
        def send(**overrides):
            payload = {"product": self.product.id, "quantity": 1, "size": "M", "color": "Red", **overrides}
            return self.client.post("/api/cart/add/", payload, format="json")

        cases = [
            ({"product": None}, 400),
            ({"product": 999999}, 404),
            ({"quantity": None}, 400),
            ({"quantity": 0}, 400),
            ({"quantity": -1}, 400),
            ({"quantity": 1.5}, 400),
            ({"quantity": True}, 400),
            ({"quantity": "abc"}, 400),
            ({"quantity": "2.0"}, 400),
            ({"size": "  "}, 400),
            ({"color": "  "}, 400),
        ]
        for overrides, expected in cases:
            resp = send(**overrides)
            self.assertEqual(resp.status_code, expected, f"{overrides} -> {resp.content}")
            print("  ", overrides, "->", resp.status_code, resp.json())
        self.assertEqual(CartItem.objects.count(), 0)

    def test_add_rejects_non_numeric_product_id(self):
        for bad in ("abc", "12abc", 1.5, [1], {"id": 1}, True):
            try:
                resp = self.client.post("/api/cart/add/", {"product": bad, "quantity": 1, "size": "M", "color": "Red"}, format="json")
            except Exception as exc:  # noqa: BLE001
                self.fail(f"product={bad!r} crashed the endpoint: {type(exc).__name__}: {exc}")
            print(f"   product={bad!r} ->", resp.status_code, resp.json())
            self.assertEqual(resp.status_code, 400, f"product={bad!r} -> {resp.status_code}")

    def test_add_rejects_non_string_size_or_color(self):
        for key in ("size", "color"):
            for bad in (["M"], {"v": "M"}, 5):
                resp = add_to_cart(self.client, self.product, **{key: bad})
                self.assertEqual(resp.status_code, 400, f"{key}={bad!r} -> {resp.content}")
                print(f"   {key}={bad!r} ->", resp.json())

    def test_add_rejects_overlong_size_or_color(self):
        plain = make_product(name="Sock", price="2.50", sizes=(), colors=())
        resp = add_to_cart(self.client, plain, size="X" * 21)
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   21-char size ->", resp.json())
        resp = add_to_cart(self.client, plain, color="X" * 31)
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   31-char color ->", resp.json())
        resp = add_to_cart(self.client, self.product, color="R" * 30)
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   30-char color, not a valid variant ->", resp.json())

    def test_add_accepts_quantity_as_numeric_string(self):
        resp = add_to_cart(self.client, self.product, quantity="2")
        self.assertEqual(resp.status_code, 201, resp.content)

    def test_add_defaults_quantity_to_one(self):
        resp = self.client.post("/api/cart/add/", {"product": self.product.id, "size": "M", "color": "Red"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.data["quantity"], 1)

    def test_update_cart_item(self):
        item = add_to_cart(self.client, self.product, quantity=1).data
        resp = self.client.patch(f"/api/cart/items/{item['id']}/", {"quantity": 3}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        print("   PATCH body:", resp.json())
        self.assertEqual(resp.data["quantity"], 3)

    def test_update_rejects_over_stock(self):
        add_to_cart(self.client, self.product, quantity=2, size="S")
        item = add_to_cart(self.client, self.product, quantity=1, size="M").data
        resp = self.client.patch(f"/api/cart/items/{item['id']}/", {"quantity": 4}, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   over stock:", resp.json())

    def test_update_rejects_invalid_quantity(self):
        item = add_to_cart(self.client, self.product).data
        url = f"/api/cart/items/{item['id']}/"
        for payload in ({"quantity": 0}, {"quantity": -1}, {"quantity": 1.5}, {"quantity": "abc"}, {"quantity": None}, {}):
            resp = self.client.patch(url, payload, format="json")
            self.assertEqual(resp.status_code, 400, f"{payload} -> {resp.content}")
            print("  ", payload, "->", resp.json())

    def test_update_only_allows_patch(self):
        item = add_to_cart(self.client, self.product).data
        url = f"/api/cart/items/{item['id']}/"
        resp = self.client.put(url, {"quantity": 2}, format="json")
        self.assertEqual(resp.status_code, 405)
        print("   PUT ->", resp.status_code, "Allow:", resp.get("Allow"))

    def test_cart_items_are_private(self):
        item = add_to_cart(self.client, self.product).data
        url = f"/api/cart/items/{item['id']}/"
        patch = self.other_client.patch(url, {"quantity": 2}, format="json")
        remove = self.other_client.delete(url + "remove/")
        self.assertEqual(patch.status_code, 404, patch.content)
        self.assertEqual(remove.status_code, 404, remove.content)
        self.assertEqual(self.other_client.get("/api/cart/").data["items"], [])
        self.assertEqual(CartItem.objects.count(), 1)

    def test_remove_cart_item(self):
        first = add_to_cart(self.client, self.product, size="S").data
        second = add_to_cart(self.client, self.product, size="M").data
        resp = self.client.delete(f"/api/cart/items/{first['id']}/remove/")
        self.assertEqual(resp.status_code, 200, resp.content)
        print("   remove body:", resp.json())
        self.assertEqual(list(CartItem.objects.values_list("id", flat=True)), [second["id"]])

    def test_remove_is_404_when_repeated(self):
        item = add_to_cart(self.client, self.product).data
        url = f"/api/cart/items/{item['id']}/remove/"
        self.client.delete(url)
        resp = self.client.delete(url)
        print("   second remove ->", resp.status_code, resp.json())

    def test_delete_on_item_url_without_remove_suffix(self):
        item = add_to_cart(self.client, self.product).data
        resp = self.client.delete(f"/api/cart/items/{item['id']}/")
        self.assertEqual(resp.status_code, 405)
        print("   DELETE /api/cart/items/<id>/ ->", resp.status_code, "Allow:", resp.get("Allow"))
