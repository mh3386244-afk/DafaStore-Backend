"""Create or update products from a JSON file (products are matched by name).

Usage: python manage.py load_products data/products.json
"""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from store.models import Product
from store.validators import (
    validate_color_list,
    validate_image_reference,
    validate_variant_list,
)


class Command(BaseCommand):
    help = "Create or update products from a JSON file (matched by name)."

    def add_arguments(self, parser):
        parser.add_argument(
            "json_file",
            help="Path of the JSON file that contains the products",
        )

    def handle(self, *args, **options):
        path = Path(options["json_file"])

        try:
            items = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CommandError(f"Cannot read {path}: {error}")

        if not isinstance(items, list):
            raise CommandError(f"{path} must contain a JSON list of products")

        created = updated = 0

        with transaction.atomic():
            for index, item in enumerate(items, start=1):
                fields = self._product_fields(item, index)

                _, was_created = Product.objects.update_or_create(
                    name=fields["name"],
                    defaults=fields,
                )

                if was_created:
                    created += 1
                else:
                    updated += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"{created} product(s) created, {updated} updated."
            )
        )

    def _product_fields(self, item, index):
        """Validate one entry of the JSON file and return the product fields."""
        name = str(item.get("name", "")) if isinstance(item, dict) else ""
        label = f"product #{index} ({name or 'unnamed'})"

        try:
            if not isinstance(item, dict):
                raise ValidationError("must be an object")

            fields = {
                "name": name.strip(),
                "description": str(item.get("description", "")).strip(),
                "price": str(item["price"]).strip(),
                "image_url": validate_image_reference(str(item.get("image_url", ""))),
                "sizes": validate_variant_list(
                    item.get("sizes", []),
                    "Sizes",
                    "size",
                    20,
                ),
                "colors": validate_color_list(item.get("colors", [])),
                "stock_quantity": int(item["stock_quantity"]),
            }

            # Same checks as the Django admin form.
            Product(**fields).full_clean()
        except KeyError as error:
            raise CommandError(f"{label}: missing field {error.args[0]!r}")
        except (TypeError, ValueError) as error:
            raise CommandError(f"{label}: {error}")
        except ValidationError as error:
            raise CommandError(
          f"{label}: {'; '.join(error.messages)}"
    )

        return fields
