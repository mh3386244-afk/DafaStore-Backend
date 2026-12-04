from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    AddToCartView,
    CartView,
    CreateOrderView,
    LoginView,
    OrderDetailView,
    OrderListView,
    ProductDetailView,
    ProductListCreateView,
    RegisterView,
    RemoveCartItemView,
    UpdateCartItemView,
    CurrentUserView,
)

urlpatterns = [
    # Authentication
    path("auth/register/", RegisterView.as_view(), name="register"),
    path("auth/login/", LoginView.as_view(), name="login"),
    path(
        "auth/token/refresh/",
        TokenRefreshView.as_view(),
        name="token_refresh",
    ),
    path("auth/me/", CurrentUserView.as_view(), name="current-user"),
    # Products
    path("products/", ProductListCreateView.as_view(), name="product-list-create"),
    path("products/<int:pk>/", ProductDetailView.as_view(), name="product-detail"),

    # Cart
    path("cart/", CartView.as_view(), name="cart-detail"),
    path("cart/add/", AddToCartView.as_view(), name="cart-add"),
    path("cart/items/<int:pk>/", UpdateCartItemView.as_view(), name="cart-item-update"),
    path("cart/items/<int:pk>/remove/", RemoveCartItemView.as_view(), name="cart-item-remove"),

    # Orders
    path("orders/", OrderListView.as_view(), name="order-list"),
    path("orders/create/", CreateOrderView.as_view(), name="order-create"),
    path("orders/<int:pk>/", OrderDetailView.as_view(), name="order-detail"),
]
