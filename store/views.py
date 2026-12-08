from collections import defaultdict
from decimal import Decimal
import re

from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404

from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework_simplejwt.tokens import RefreshToken

from .models import Cart, CartItem, Order, OrderItem, Product
from .permissions import IsAdminOrReadOnly
from .validators import color_names

from .serializers import (
    CartItemSerializer,
    CartSerializer,
    OrderSerializer,
    ProductSerializer,
    RegisterSerializer,
)


def _parse_positive_int(value, default=None):
    if value is None:
        return default

    if isinstance(value, bool):
        return None

    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None

    if str(value).strip() != str(parsed):
        return None

    return parsed if parsed >= 1 else None


def _variant_name(value):
    """Accept a size/color as its plain name ("Black") or as the product's object."""
    if isinstance(value, dict):
        return value.get("name")

    return value


# =========================
# Register
# =========================

class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)

        if serializer.is_valid():
            user = serializer.save()
            refresh = RefreshToken.for_user(user)

            return Response(
                {
                    "message": "User registered successfully",
                    "refresh": str(refresh),
                    "access": str(refresh.access_token),
                },
                status=status.HTTP_201_CREATED,
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST,
        )


# =========================
# Login
# =========================

class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        email = request.data.get("email")
        password = request.data.get("password")

        if (
            not isinstance(email, str)
            or not isinstance(password, str)
            or not email.strip()
            or not password
        ):
            return Response(
                {"error": "Email and password are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = authenticate(
            request,
            email=email.strip().lower(),
            password=password,
        )

        if user is not None:
            refresh = RefreshToken.for_user(user)

            return Response(
                {
                    "message": "Login successful",
                    "refresh": str(refresh),
                    "access": str(refresh.access_token),
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {"error": "Invalid email or password."},
            status=status.HTTP_401_UNAUTHORIZED,
        )


# =========================
# Current User
# =========================

class CurrentUserView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        return Response(
            {
                "id": user.id,
                "full_name": user.full_name,
                "email": user.email,
                "role": user.role,
            },
            status=status.HTTP_200_OK,
        )


# =========================
# Products
# =========================

class ProductListCreateView(generics.ListCreateAPIView):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer
    permission_classes = [IsAdminOrReadOnly]


class ProductDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer
    permission_classes = [IsAdminOrReadOnly]

    def delete(self, request, *args, **kwargs):
        try:
            return super().delete(request, *args, **kwargs)

        except ProtectedError:
            return Response(
                {
                    "error": (
                        "Cannot delete product because "
                        "it is referenced in orders"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


# =========================
# Cart
# =========================

class CartView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        cart, _ = Cart.objects.prefetch_related(
            "items__product"
        ).get_or_create(
            user=request.user
        )

        serializer = CartSerializer(cart)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


# =========================
# Add To Cart
# =========================

class AddToCartView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):

        product_id = request.data.get("product")

        if product_id is None:
            return Response(
                {"product": "This field is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        product_id = _parse_positive_int(product_id)

        if product_id is None:
            return Response(
                {"product": "Enter a valid positive product ID."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        quantity = _parse_positive_int(
            request.data.get("quantity", 1),
            default=None,
        )

        if quantity is None:
            return Response(
                {
                    "quantity": (
                        "Quantity must be an integer "
                        "greater than or equal to 1."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        size = _variant_name(request.data.get("size", ""))
        color = _variant_name(request.data.get("color", ""))

        if size is None:
            size = ""

        if color is None:
            color = ""

        if not isinstance(size, str):
            return Response(
                {"size": "Size must be a string."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(color, str):
            return Response(
                {"color": "Color must be a string."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        size = size.strip()
        color = color.strip()

        if len(size) > 20:
            return Response(
                {"size": "Size must not exceed 20 characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(color) > 30:
            return Response(
                {"color": "Color must not exceed 30 characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        product = get_object_or_404(
            Product.objects.select_for_update(),
            pk=product_id,
        )

        available_sizes = product.sizes or []
        available_colors = color_names(product.colors)

        # Validate size
        if available_sizes:
            if not size:
                return Response(
                    {"size": "Please select a size."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if size not in available_sizes:
                return Response(
                    {
                        "size": (
                            f"Invalid size '{size}'. "
                            f"Available: {available_sizes}"
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        elif size:
            return Response(
                {"size": "This product does not have size options."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate color
        if available_colors:
            if not color:
                return Response(
                    {"color": "Please select a color."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if color not in available_colors:
                return Response(
                    {
                        "color": (
                            f"Invalid color '{color}'. "
                            f"Available: {available_colors}"
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        elif color:
            return Response(
                {"color": "This product does not have color options."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cart, _ = Cart.objects.get_or_create(
            user=request.user
        )

        existing_quantity = sum(
            CartItem.objects.filter(
                cart=cart,
                product=product,
            ).values_list("quantity", flat=True)
        )

        if existing_quantity + quantity > product.stock_quantity:
            return Response(
                {
                    "quantity": (
                        f"Only {product.stock_quantity} item(s) "
                        f"available in stock. "
                        f"Currently {existing_quantity} in cart."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        cart_item, created = CartItem.objects.get_or_create(
            cart=cart,
            product=product,
            size=size,
            color=color,
            defaults={
                "quantity": quantity,
            },
        )

        if not created:
            cart_item.quantity += quantity

            cart_item.save(
                update_fields=["quantity"]
            )

        serializer = CartItemSerializer(cart_item)

        return Response(
            serializer.data,
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )


# =========================
# Update Cart Item
# =========================

class UpdateCartItemView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, pk):

        cart_item = get_object_or_404(
            CartItem.objects.select_for_update(
                of=("self",)
            ).select_related(
                "product",
                "cart",
            ),
            pk=pk,
            cart__user=request.user,
        )

        quantity = _parse_positive_int(
            request.data.get("quantity"),
            default=None,
        )

        if quantity is None:
            return Response(
                {
                    "quantity": (
                        "Quantity must be an integer "
                        "greater than or equal to 1."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        other_quantity = sum(
            CartItem.objects.filter(
                cart=cart_item.cart,
                product=cart_item.product,
            )
            .exclude(pk=cart_item.pk)
            .values_list("quantity", flat=True)
        )

        total_quantity = other_quantity + quantity

        if total_quantity > cart_item.product.stock_quantity:
            return Response(
                {
                    "quantity": (
                        f"Only {cart_item.product.stock_quantity} "
                        f"item(s) available in stock."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        cart_item.quantity = quantity

        cart_item.save(
            update_fields=["quantity"]
        )

        serializer = CartItemSerializer(cart_item)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


# =========================
# Remove Cart Item
# =========================

class RemoveCartItemView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):

        cart_item = get_object_or_404(
            CartItem,
            pk=pk,
            cart__user=request.user,
        )

        cart_item.delete()

        return Response(
            {"message": "Product removed from cart"},
            status=status.HTTP_200_OK,
        )


# =========================
# Create Order
# =========================

class CreateOrderView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):

        required_fields = [
            "customer_name",
            "customer_phone",
            "shipping_street",
            "shipping_city",
            "shipping_country",
        ]

        field_max_lengths = {
            "customer_name": 150,
            "customer_phone": 11,
            "shipping_street": 255,
            "shipping_city": 100,
            "shipping_country": 100,
        }

        order_data = {}

        # Validate required fields and maximum lengths
        for field in required_fields:
            value = request.data.get(field)

            if value is None:
                return Response(
                    {"error": f"{field} is required"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not isinstance(value, str):
                return Response(
                    {"error": f"{field} must be a string."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            value = value.strip()

            if not value:
                return Response(
                    {"error": f"{field} is required"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            max_length = field_max_lengths[field]

            if len(value) > max_length:
                return Response(
                    {
                        field: (
                            f"{field} must not exceed "
                            f"{max_length} characters."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            order_data[field] = value

        # Validate phone number
        if not re.fullmatch(
            r"[0-9]{11}",
            order_data["customer_phone"],
        ):
            return Response(
                {
                    "customer_phone": (
                        "Phone number must be exactly 11 digits."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Get and lock user's cart
        cart = (
            Cart.objects.select_for_update()
            .filter(user=request.user)
            .first()
        )

        if cart is None:
            return Response(
                {"error": "Your cart is empty"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cart_items = list(
            cart.items.select_related("product")
        )

        if not cart_items:
            return Response(
                {"error": "Your cart is empty"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Calculate requested quantities
        requested_quantities = defaultdict(int)

        for item in cart_items:
            requested_quantities[item.product_id] += item.quantity

        product_ids = list(requested_quantities.keys())

        # Lock products
        products = Product.objects.select_for_update().filter(
            id__in=product_ids
        )

        products_dict = {
            product.id: product
            for product in products
        }

        total_amount = Decimal("0.00")

        # Check stock and calculate total
        for product_id, requested_quantity in requested_quantities.items():

            product = products_dict.get(product_id)

            if product is None:
                return Response(
                    {
                        "error": (
                            "A product in your cart "
                            "no longer exists"
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if product.stock_quantity < requested_quantity:
                return Response(
                    {
                        "error": (
                            f"Not enough stock for {product.name}. "
                            f"Available: {product.stock_quantity}"
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            total_amount += (
                product.price * requested_quantity
            )

        # Create order
        order = Order.objects.create(
            user=request.user,
            cart=cart,
            total_amount=total_amount,
            **order_data,
        )

        # Create order items
        order_items = []

        for item in cart_items:

            product = products_dict[item.product_id]

            order_items.append(
                OrderItem(
                    order=order,
                    product=product,
                    quantity=item.quantity,
                    size=item.size,
                    color=item.color,
                    unit_price=product.price,
                )
            )

        OrderItem.objects.bulk_create(order_items)

        # Deduct stock
        for product_id, requested_quantity in requested_quantities.items():

            product = products_dict[product_id]

            product.stock_quantity -= requested_quantity

            product.save(
                update_fields=["stock_quantity"]
            )

        # Clear cart
        cart.items.all().delete()

        # Get order with its items
        order = Order.objects.prefetch_related(
            "items__product"
        ).get(
            pk=order.pk
        )

        serializer = OrderSerializer(order)

        return Response(
            {
                "message": "Order created successfully",
                "order": serializer.data,
            },
            status=status.HTTP_201_CREATED,
        )


# =========================
# Order List
# =========================

class OrderListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        orders = (
            Order.objects.filter(user=request.user)
            .prefetch_related("items__product")
            .order_by("-order_date", "-id")
        )

        serializer = OrderSerializer(
            orders,
            many=True,
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


# =========================
# Order Detail
# =========================

class OrderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):

        order = get_object_or_404(
            Order.objects.prefetch_related("items__product"),
            pk=pk,
            user=request.user,
        )

        serializer = OrderSerializer(order)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )