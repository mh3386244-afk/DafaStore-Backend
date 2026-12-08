
from django.contrib.auth.password_validation import validate_password
from django.core.validators import RegexValidator
from rest_framework import serializers

from .models import Cart, CartItem, Order, OrderItem, Product, User
from .validators import (
    validate_color_list,
    validate_image_reference,
    validate_variant_list,
)


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        min_length=8,
        validators=[validate_password],
    )

    confirm_password = serializers.CharField(write_only=True)

    phone = serializers.CharField(
        required=False,
        allow_blank=True,
        validators=[
            RegexValidator(
                regex=r"^[0-9]{11}$",
                message="Phone number must be exactly 11 digits.",
            )
        ],
    )

    class Meta:
        model = User
        fields = [
            "full_name",
            "email",
            "phone",
            "password",
            "confirm_password",
        ]

    def validate_full_name(self, value):
        value = value.strip()

        if len(value) < 3:
            raise serializers.ValidationError(
                "Full name must be at least 3 characters."
            )

        if len(value) > 150:
            raise serializers.ValidationError(
                "Full name must not exceed 150 characters."
            )

        return value

    def validate_email(self, value):
        value = value.lower().strip()

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "This email is already registered."
            )

        return value

    def validate(self, data):
        if data["password"] != data["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })

        return data

    def create(self, validated_data):
        validated_data.pop("confirm_password")

        user = User.objects.create_user(**validated_data)

        return user


class ProductSerializer(serializers.ModelSerializer):
    in_stock = serializers.BooleanField(read_only=True)

    image_url = serializers.CharField(
        allow_blank=True,
        required=False,
        max_length=200,
        help_text=(
            "A full link (https://...) or a file of this project "
            "like /media/products/photo.jpg"
        ),
    )

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "description",
            "price",
            "image_url",
            "sizes",
            "colors",
            "stock_quantity",
            "in_stock",
        ]

    def validate_image_url(self, value):
        return validate_image_reference(value)

    def validate_sizes(self, value):
        return validate_variant_list(value, "Sizes", "size", 20)

    def validate_colors(self, value):
        return validate_color_list(value)

    def to_representation(self, instance):
        data = super().to_representation(instance)

        image_url = data.get("image_url") or ""
        request = self.context.get("request")

        if image_url.startswith("/") and request is not None:
            data["image_url"] = request.build_absolute_uri(image_url)

        return data


class CartItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source="product.name",
        read_only=True,
    )

    product_price = serializers.DecimalField(
        source="product.price",
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    product_image_url = serializers.CharField(
        source="product.image_url",
        read_only=True,
    )

    subtotal = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = CartItem
        fields = [
            "id",
            "product",
            "product_name",
            "product_price",
            "product_image_url",
            "quantity",
            "size",
            "color",
            "subtotal",
        ]


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)

    total_price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = Cart
        fields = [
            "id",
            "items",
            "total_price",
            "created_at",
        ]


class OrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source="product.name",
        read_only=True,
    )

    subtotal = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "quantity",
            "size",
            "color",
            "unit_price",
            "subtotal",
        ]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "user",
            "items",
            "shipping_street",
            "shipping_city",
            "shipping_country",
            "order_date",
            "tracking_number",
            "total_amount",
            "customer_name",
            "customer_phone",
        ]
        read_only_fields = fields
