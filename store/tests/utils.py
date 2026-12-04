"""Shared helpers for the store test suite."""

from decimal import Decimal

from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from store.models import Product, User

PASSWORD = "StrongPass123!"


def color(name, code):
    """A product colour in the shape the API uses."""
    return {"name": name, "code": code}


def make_user(email="user@example.com", password=PASSWORD, role="customer", **extra):
    return User.objects.create_user(
        email=email,
        password=password,
        full_name=extra.pop("full_name", "Test User"),
        role=role,
        **extra,
    )


def make_product(
    name="T-Shirt",
    price="19.99",
    stock=10,
    sizes=("S", "M", "L"),
    colors=(("Red", "#FF0000"), ("Blue", "#0000FF")),
):
    return Product.objects.create(
        name=name,
        price=Decimal(price),
        stock_quantity=stock,
        sizes=list(sizes),
        colors=[color(color_name, code) for color_name, code in colors],
    )


def register(client, email="new@example.com", password=PASSWORD, **overrides):
    payload = {
        "full_name": "New User",
        "email": email,
        "password": password,
        "confirm_password": password,
        **overrides,
    }
    return client.post("/api/auth/register/", payload, format="json")


def login(client, email, password=PASSWORD):
    return client.post(
        "/api/auth/login/", {"email": email, "password": password}, format="json"
    )


def jwt_client(user):
    """DRF client that authenticates exactly like the frontend: Bearer token."""
    client = APIClient()
    refresh = RefreshToken.for_user(user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {str(refresh.access_token)}")
    return client


def order_payload(**overrides):
    return {
        "customer_name": "Ahmed Ali",
        "customer_phone": "01012345678",
        "shipping_street": "12 Tahrir St",
        "shipping_city": "Cairo",
        "shipping_country": "Egypt",
        **overrides,
    }


def add_to_cart(client, product=None, quantity=1, size="M", color="Red", **overrides):
    payload = {
        "product": product.id if product is not None else None,
        "quantity": quantity,
        "size": size,
        "color": color,
        **overrides,
    }
    return client.post("/api/cart/add/", payload, format="json")


def create_order(client, **overrides):
    return client.post("/api/orders/create/", order_payload(**overrides), format="json")
