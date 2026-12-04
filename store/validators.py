import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.core.validators import URLValidator

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def validate_variant_list(value, plural, singular, max_length):
    """Validate the ``sizes`` list of a product.

    Shared by the API serializer and the Django admin form, so both entry
    points accept exactly the same data. Returns the cleaned list.
    """
    capitalized = singular.capitalize()

    if not isinstance(value, list):
        raise ValidationError(
            f"{plural} must be a list of strings."
        )

    cleaned = []

    for item in value:
        if not isinstance(item, str):
            raise ValidationError(
                f"Every {singular} must be a string."
            )

        item = item.strip()

        if not item:
            raise ValidationError(
                f"{capitalized} cannot be empty."
            )

        if len(item) > max_length:
            raise ValidationError(
                f"Each {singular} must not exceed {max_length} characters."
            )

        if item in cleaned:
            raise ValidationError(
                f"{plural} must be unique."
            )

        cleaned.append(item)

    return cleaned


def validate_color_list(value):
    """Validate the ``colors`` of a product.

    Shared by the API serializer and the Django admin form. Every color is a
    ``{"name": ..., "code": ...}`` object, where the code is a 6-digit hex
    color. Returns the cleaned list (names trimmed, codes in upper-case).
    """
    if not isinstance(value, list):
        raise ValidationError(
            "Colors must be a list of objects with a name and a code."
        )

    cleaned = []
    names = set()

    for color in value:
        if not isinstance(color, dict) or set(color) != {"name", "code"}:
            raise ValidationError(
                "Every color must be an object with a name and a code."
            )

        name = color["name"]
        code = color["code"]

        if not isinstance(name, str):
            raise ValidationError(
                "Every color name must be a string."
            )

        name = name.strip()

        if not name:
            raise ValidationError(
                "Color name cannot be empty."
            )

        if len(name) > 30:
            raise ValidationError(
                "Each color name must not exceed 30 characters."
            )

        if not isinstance(code, str) or not HEX_COLOR.match(code):
            raise ValidationError(
                "Every color code must be a 6-digit hex color like #000000."
            )

        if name in names:
            raise ValidationError(
                "Colors must be unique."
            )

        names.add(name)
        cleaned.append({"name": name, "code": code.upper()})

    return cleaned


def color_names(colors):
    """Names of a product's colors. Also reads old data where colors were plain strings."""
    names = []

    for color in colors or []:
        if isinstance(color, dict) and isinstance(color.get("name"), str):
            names.append(color["name"])
        elif isinstance(color, str):
            names.append(color)

    return names


def validate_image_reference(value):
    """A product image is either a full URL or a file of this project, like /media/products/a.jpg."""
    value = (value or "").strip()

    if not value:
        return ""

    if value.startswith(settings.MEDIA_URL):
        path = value[len(settings.MEDIA_URL):]

        if not default_storage.exists(path):
            raise ValidationError(
                "This file does not exist in the project's media folder."
            )

        return value

    URLValidator(message="Enter a valid URL.")(value)

    return value
