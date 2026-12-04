from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import ReadOnlyPasswordHashField
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.utils.text import slugify

from .models import Cart, CartItem, Order, OrderItem, Product, User
from .validators import (
    validate_color_list,
    validate_image_reference,
    validate_variant_list,
)


# Form for creating users
class AdminUserCreationForm(forms.ModelForm):
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput,
    )

    password2 = forms.CharField(
        label="Confirm Password",
        widget=forms.PasswordInput,
    )

    class Meta:
        model = User
        fields = ("email", "full_name", "phone", "role")

    def clean_email(self):
        # API login lower-cases the email before looking the user up.
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        cleaned_data = super().clean()

        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")

        if password1 and password2 and password1 != password2:
            self.add_error(
                "password2",
                "Passwords do not match.",
            )

        return cleaned_data

    def _post_clean(self):
        super()._post_clean()

        # Run the project's password validators, like Django's UserCreationForm.
        password = self.cleaned_data.get("password2")

        if password:
            try:
                validate_password(password, self.instance)
            except ValidationError as error:
                self.add_error("password2", error)

    def save(self, commit=True):
        user = super().save(commit=False)

        user.set_password(
            self.cleaned_data["password1"]
        )

        if commit:
            user.save()
            self.save_m2m()

        return user


# Form for updating users
class AdminUserChangeForm(forms.ModelForm):
    password = ReadOnlyPasswordHashField()

    class Meta:
        model = User
        fields = "__all__"

    def clean_email(self):
        # API login lower-cases the email before looking the user up.
        return self.cleaned_data["email"].strip().lower()


# Custom User Admin
@admin.register(User)
class CustomUserAdmin(UserAdmin):
    form = AdminUserChangeForm
    add_form = AdminUserCreationForm

    model = User

    list_display = (
        "email",
        "full_name",
        "role",
        "is_staff",
        "is_active",
    )

    list_filter = (
        "role",
        "is_staff",
        "is_active",
    )

    search_fields = (
        "email",
        "full_name",
    )

    ordering = ("email",)

    fieldsets = (
        (None, {
            "fields": ("email", "password"),
        }),
        ("Personal Info", {
            "fields": ("full_name", "phone"),
        }),
        ("Permissions", {
            "fields": (
                "role",
                "is_active",
                "is_staff",
                "is_superuser",
                "groups",
                "user_permissions",
            ),
        }),
        ("Important Dates", {
            "fields": ("last_login", "date_joined"),
        }),
    )

    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": (
                "email",
                "full_name",
                "phone",
                "role",
                "password1",
                "password2",
                "is_staff",
                "is_active",
                "is_superuser",
            ),
        }),
    )


# Product admin
PRODUCT_IMAGE_EXTENSIONS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
)


class ProductAdminForm(forms.ModelForm):
    image = forms.FileField(
        required=False,
        label="Upload photo",
        help_text=(
            "JPG, PNG, WEBP or GIF. Saved in media/products/ "
            "and used as the product image."
        ),
    )

    image_url = forms.CharField(
        required=False,
        max_length=200,
        label="Image url",
        help_text=(
            "Optional: a full link (https://...). "
            "Ignored when a photo is uploaded above."
        ),
    )

    sizes = forms.JSONField(
        required=False,
        initial=[],
        label="Sizes",
        help_text=(
            'A JSON list of unique sizes, for example ["M", "L", "XL", "XXL"]. '
            "Leave [] for a product without sizes."
        ),
    )

    colors = forms.JSONField(
        required=False,
        initial=[],
        label="Colors",
        help_text=(
            'A JSON list like [{"name": "Black", "code": "#000000"}]. '
            "Leave [] for a product without colors."
        ),
    )

    class Meta:
        model = Product
        fields = "__all__"
        field_order = [
            "name",
            "description",
            "price",
            "image",
            "image_url",
            "sizes",
            "colors",
            "stock_quantity",
        ]

    def clean_image(self):
        upload = self.cleaned_data.get("image")

        if upload is not None:
            extension = Path(upload.name).suffix.lower()

            if extension not in PRODUCT_IMAGE_EXTENSIONS:
                raise ValidationError(
                    "Unsupported file type. Use JPG, PNG, WEBP or GIF."
                )

        return upload

    def clean_image_url(self):
        return validate_image_reference(self.cleaned_data.get("image_url"))

    def clean_sizes(self):
        # An emptied field arrives as None, and the column does not allow NULL.
        return validate_variant_list(
            self.cleaned_data.get("sizes") or [],
            "Sizes",
            "size",
            20,
        )

    def clean_colors(self):
        return validate_color_list(self.cleaned_data.get("colors") or [])

    def save(self, commit=True):
        product = super().save(commit=False)

        upload = self.cleaned_data.get("image")

        if upload is not None:
            stem = slugify(Path(upload.name).stem) or "product"
            extension = Path(upload.name).suffix.lower()
            saved_name = default_storage.save(
                f"products/{stem}{extension}",
                upload,
            )

            product.image_url = settings.MEDIA_URL + saved_name

        if commit:
            product.save()

        return product


class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm

    list_display = (
        "name",
        "price",
        "stock_quantity",
        "in_stock",
    )

    search_fields = (
        "name",
        "description",
    )


admin.site.register(Product, ProductAdmin)


# Register other models
admin.site.register([
    Cart,
    CartItem,
    Order,
    OrderItem,
])
