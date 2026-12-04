import threading

from django.db import connections
from django.test import TransactionTestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from store.models import CartItem, Order
from store.tests.utils import make_product, make_user, order_payload


def _client_for(user):
    # A JWT client per thread: every request is independent, with its own
    # database connection and transaction, like two users on a live server.
    client = APIClient()
    refresh = RefreshToken.for_user(user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {str(refresh.access_token)}")
    return client


class ConcurrencyTests(TransactionTestCase):
    """Genuinely parallel requests against PostgreSQL.

    Each thread opens its own connection, so these are separate transactions
    exactly like two users hitting a live server at the same moment.
    """

    def _run_in_parallel(self, calls):
        barrier = threading.Barrier(len(calls))
        results = [None] * len(calls)

        def worker(index, func):
            try:
                barrier.wait(timeout=30)
                results[index] = func()
            except Exception as exc:  # noqa: BLE001
                results[index] = exc
            finally:
                connections.close_all()

        threads = [threading.Thread(target=worker, args=(i, call)) for i, call in enumerate(calls)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=90)
        return results

    def _statuses(self, results):
        statuses = []
        for result in results:
            if isinstance(result, Exception):
                self.fail(f"request crashed: {type(result).__name__}: {result}")
            statuses.append(result.status_code)
            body = result.json()
            print("   ->", result.status_code, body.get("error") or body.get("quantity") or body.get("message"))
        return statuses

    def test_parallel_checkout_cannot_oversell(self):
        product = make_product(stock=5)
        clients = []
        for index in range(2):
            user = make_user(email=f"buyer{index}@example.com")
            client = _client_for(user)
            resp = client.post("/api/cart/add/", {"product": product.id, "quantity": 5, "size": "M", "color": "Red"}, format="json")
            self.assertEqual(resp.status_code, 201, resp.content)
            clients.append(client)

        results = self._run_in_parallel(
            [lambda c=c: c.post("/api/orders/create/", order_payload(), format="json") for c in clients]
        )
        statuses = self._statuses(results)
        self.assertEqual(sorted(statuses), [201, 400], "expected exactly one successful order and one 'not enough stock'")
        product.refresh_from_db()
        self.assertEqual(product.stock_quantity, 0)
        self.assertEqual(Order.objects.count(), 1)

    def test_parallel_add_same_variant_is_merged_not_duplicated(self):
        product = make_product(stock=10)
        user = make_user(email="parallel@example.com")
        clients = [_client_for(user), _client_for(user)]
        payload = {"product": product.id, "quantity": 1, "size": "M", "color": "Red"}

        results = self._run_in_parallel(
            [lambda c=c: c.post("/api/cart/add/", payload, format="json") for c in clients]
        )
        self._statuses(results)
        self.assertEqual(CartItem.objects.count(), 1, "the same variant ended up in more than one cart row")
        self.assertEqual(CartItem.objects.get().quantity, 2)

    def test_last_item_in_two_carts_is_sold_once(self):
        # Stock is reserved at checkout, not when adding to the cart, so two
        # users can legitimately both hold the last item in their carts.
        product = make_product(stock=1)
        clients = []
        for index in range(2):
            user = make_user(email=f"racer{index}@example.com")
            clients.append(_client_for(user))
        payload = {"product": product.id, "quantity": 1, "size": "M", "color": "Red"}
        for client in clients:
            resp = client.post("/api/cart/add/", payload, format="json")
            self.assertEqual(resp.status_code, 201, resp.content)
        print("   last item added to two carts -> 201, 201 (reservation happens at checkout)")

        results = self._run_in_parallel(
            [lambda c=c: c.post("/api/orders/create/", order_payload(), format="json") for c in clients]
        )
        statuses = self._statuses(results)
        self.assertEqual(sorted(statuses), [201, 400], "the last item was sold twice")
        self.assertEqual(Order.objects.count(), 1)
