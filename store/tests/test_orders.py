import json
from decimal import Decimal

from django.test import TestCase

from store.models import CartItem, Order, OrderItem, Product
from store.tests.utils import add_to_cart, create_order, make_product, make_user, jwt_client

ADDRESS_FIELDS = (
    "customer_name",
    "customer_phone",
    "shipping_street",
    "shipping_city",
    "shipping_country",
)


class OrderTests(TestCase):
    def setUp(self):
        self.user = make_user(email="buyer@example.com")
        self.client = jwt_client(self.user)
        self.other = make_user(email="other@example.com")
        self.other_client = jwt_client(self.other)
        self.product = make_product(price="19.99", stock=5)
        self.sock = make_product(name="Sock", price="2.50", stock=100, sizes=(), colors=())

    def test_create_order_success(self):
        add_to_cart(self.client, self.product, quantity=2, size="M", color="Red")
        add_to_cart(self.client, self.sock, quantity=3, size="", color="")
        resp = create_order(self.client)
        self.assertEqual(resp.status_code, 201, resp.content)
        print("   201 body:", json.dumps(resp.json(), indent=2, default=str))
        order = Order.objects.get()
        self.assertEqual(order.user, self.user)
        self.assertEqual(order.total_amount, Decimal("47.48"))
        self.assertEqual(order.customer_name, "Ahmed Ali")
        self.assertEqual(order.customer_phone, "01012345678")
        self.assertEqual(sorted(OrderItem.objects.values_list("quantity", flat=True)), [2, 3])
        shirt_item = OrderItem.objects.get(product=self.product)
        self.assertEqual((shirt_item.unit_price, shirt_item.size, shirt_item.color), (Decimal("19.99"), "M", "Red"))
        sock_item = OrderItem.objects.get(product=self.sock)
        self.assertEqual((sock_item.size, sock_item.color), ("", ""))
        self.product.refresh_from_db()
        self.sock.refresh_from_db()
        self.assertEqual((self.product.stock_quantity, self.sock.stock_quantity), (3, 97))
        self.assertEqual(CartItem.objects.count(), 0)

    def test_subtotals_are_strings_like_every_other_amount(self):
        add_to_cart(self.client, self.sock, quantity=3, size="", color="")
        resp = create_order(self.client).json()["order"]
        item = resp["items"][0]
        print("   unit_price:", repr(item["unit_price"]), "| subtotal:", repr(item["subtotal"]), "| total_amount:", repr(resp["total_amount"]))
        self.assertEqual(item["subtotal"], "7.50")
        self.assertIsInstance(resp["total_amount"], str)

    def test_stock_is_reduced_across_variants(self):
        add_to_cart(self.client, self.product, quantity=2, size="S")
        add_to_cart(self.client, self.product, quantity=2, size="M")
        resp = create_order(self.client)
        self.assertEqual(resp.status_code, 201, resp.content)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 1)
        self.assertEqual(len(resp.data["order"]["items"]), 2)
        self.assertEqual(resp.data["order"]["total_amount"], "79.96")

    def test_create_order_with_empty_cart(self):
        self.client.get("/api/cart/")
        resp = create_order(self.client)
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   empty cart:", resp.json())

    def test_create_order_before_cart_exists(self):
        resp = create_order(self.client)
        print("   cart never fetched ->", resp.status_code, resp.json())
        self.assertEqual(resp.status_code, 400, "an empty cart should be reported as 400, not as a missing resource")
        self.assertEqual(resp.json().get("error"), "Your cart is empty")

    def test_create_order_requires_every_field(self):
        add_to_cart(self.client, self.product)
        for field in ADDRESS_FIELDS:
            resp = create_order(self.client, **{field: ""})
            self.assertEqual(resp.status_code, 400, f"{field}='' -> {resp.content}")
            print(f"   {field} missing:", resp.json())
            self.assertEqual(resp.json().get("error"), f"{field} is required")
        self.assertEqual(Order.objects.count(), 0)

    def test_create_order_rejects_bad_phone(self):
        add_to_cart(self.client, self.product)
        for phone in ("0101234567", "012345678901", "0101234567a", "۰۱۰۱۲۳۴۵۶۷٨", "٠١٠١٢٣٤٥٦٧٨", "+201012345678"):
            resp = create_order(self.client, customer_phone=phone)
            self.assertEqual(resp.status_code, 400, f"{phone!r} -> {resp.content}")
            print(f"   phone={phone!r}:", resp.json())
        self.assertEqual(Order.objects.count(), 0)

    def _ensure_cart_has_item(self):
        if not CartItem.objects.filter(cart__user=self.user).exists():
            add_to_cart(self.client, self.product)

    def test_create_order_rejects_null_fields(self):
        for field in ADDRESS_FIELDS:
            self._ensure_cart_has_item()
            resp = create_order(self.client, **{field: None})
            print(f"   {field}=null ->", resp.status_code, resp.json())
            self.assertEqual(resp.status_code, 400, f"{field}=null accepted")
            self.assertEqual(resp.json().get("error"), f"{field} is required")
        self.assertEqual(Order.objects.count(), 0)

    def test_create_order_rejects_non_string_fields(self):
        for field in ADDRESS_FIELDS:
            self._ensure_cart_has_item()
            resp = create_order(self.client, **{field: 123})
            print(f"   {field}=123 ->", resp.status_code, resp.json())
            self.assertEqual(resp.status_code, 400, f"{field}=123 accepted")
            self.assertEqual(resp.json().get("error"), f"{field} must be a string.")
        self.assertEqual(Order.objects.count(), 0)

    def test_create_order_rejects_overlong_fields(self):
        limits = {
            "customer_name": (150, "A" * 200),
            "shipping_street": (255, "A" * 300),
            "shipping_city": (100, "A" * 150),
            "shipping_country": (100, "A" * 150),
        }
        for field, (limit, value) in limits.items():
            self._ensure_cart_has_item()
            try:
                resp = create_order(self.client, **{field: value})
            except Exception as exc:  # noqa: BLE001
                self.fail(f"{field} ({len(value)} chars) crashed: {type(exc).__name__}: {exc}")
            print(f"   {field}: {len(value)} chars (max {limit}) ->", resp.status_code, resp.json())
            self.assertEqual(resp.status_code, 400, f"{field}: overlong value accepted")
            self.assertEqual(resp.json().get(field), f"{field} must not exceed {limit} characters.")
        self.assertEqual(Order.objects.count(), 0)

    def test_create_order_trims_whitespace(self):
        add_to_cart(self.client, self.product)
        resp = create_order(self.client, customer_name="  Ahmed Ali  ")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(Order.objects.get().customer_name, "Ahmed Ali")

    def test_create_order_when_stock_dropped(self):
        add_to_cart(self.client, self.product, quantity=5)
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=2)
        resp = create_order(self.client)
        self.assertEqual(resp.status_code, 400, resp.content)
        print("   stock dropped:", resp.json())
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CartItem.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 2)

    def test_order_prices_are_a_snapshot(self):
        add_to_cart(self.client, self.product, quantity=1)
        create_order(self.client)
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("99.99"))
        order_id = Order.objects.get().id
        resp = self.client.get(f"/api/orders/{order_id}/")
        self.assertEqual(resp.data["items"][0]["unit_price"], "19.99")
        self.assertEqual(resp.data["total_amount"], "19.99")

    def test_order_list_is_private_and_newest_first(self):
        add_to_cart(self.client, self.product, quantity=1)
        first = create_order(self.client).data["order"]["id"]
        add_to_cart(self.client, self.product, quantity=1)
        second = create_order(self.client).data["order"]["id"]
        add_to_cart(self.other_client, self.product, quantity=1)
        create_order(self.other_client)

        resp = self.client.get("/api/orders/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([o["id"] for o in resp.data], [second, first])
        print("   list length:", len(resp.data), "| item keys:", list(resp.data[0].keys()))

    def test_order_detail_is_private(self):
        add_to_cart(self.client, self.product, quantity=1)
        order_id = create_order(self.client).data["order"]["id"]
        mine = self.client.get(f"/api/orders/{order_id}/")
        theirs = self.other_client.get(f"/api/orders/{order_id}/")
        self.assertEqual(mine.status_code, 200)
        self.assertEqual(theirs.status_code, 404, theirs.content)
        print("   foreign order ->", theirs.status_code, theirs.json())

    def test_orders_cannot_be_modified_through_api(self):
        add_to_cart(self.client, self.product, quantity=1)
        order_id = create_order(self.client).data["order"]["id"]
        url = f"/api/orders/{order_id}/"
        for method in ("put", "patch", "delete"):
            resp = getattr(self.client, method)(url, {"total_amount": "1.00"}, format="json")
            self.assertEqual(resp.status_code, 405, f"{method} -> {resp.content}")
            print(f"   {method.upper()} /api/orders/<id>/ ->", resp.status_code)

    def test_admin_role_user_can_order(self):
        admin = jwt_client(make_user(email="admin@example.com", role="admin"))
        add_to_cart(admin, self.product)
        resp = create_order(admin)
        self.assertEqual(resp.status_code, 201, resp.content)
