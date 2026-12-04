import json
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from store.models import Product
from store.tests.utils import color


def entry(**overrides):
    """One valid product as it appears in data/products.json."""
    return {
        "name": "Classic Hoodie",
        "description": "White hoodie with a laurel logo",
        "price": "549.00",
        "image_url": "",
        "sizes": ["M", "L", "XL", "XXL"],
        "colors": [color("White", "#FFFFFF"), color("Black", "#000000")],
        "stock_quantity": 140,
        **overrides,
    }


class LoadProductsTests(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(media.cleanup)
        self.folder = Path(media.name)
        self.products_file = self.folder / "products.json"
        default_storage.save("products/hoodie.jpg", ContentFile(b"not a real image"))

    def _load(self, items):
        self.products_file.write_text(json.dumps(items), encoding="utf-8")
        call_command("load_products", str(self.products_file), stdout=StringIO())

    def test_creates_products(self):
        self._load(
            [
                entry(),
                entry(
                    name="Bomber Jacket",
                    price="1299.00",
                    image_url="/media/products/hoodie.jpg",
                    stock_quantity=70,
                ),
            ]
        )
        self.assertEqual(Product.objects.count(), 2)
        hoodie = Product.objects.get(name="Classic Hoodie")
        self.assertEqual(hoodie.price, Decimal("549.00"))
        self.assertEqual(hoodie.stock_quantity, 140)
        self.assertEqual(hoodie.sizes, ["M", "L", "XL", "XXL"])
        self.assertEqual(hoodie.colors, [color("White", "#FFFFFF"), color("Black", "#000000")])
        self.assertEqual(Product.objects.get(name="Bomber Jacket").image_url, "/media/products/hoodie.jpg")

    def test_running_again_updates_without_duplicating(self):
        self._load([entry()])
        self._load([entry(price="599.00", stock_quantity=100), entry(name="Cap", price="99.00")])
        self.assertEqual(Product.objects.count(), 2)
        hoodie = Product.objects.get(name="Classic Hoodie")
        self.assertEqual(hoodie.price, Decimal("599.00"))
        self.assertEqual(hoodie.stock_quantity, 100)

    def test_missing_picture_is_reported_and_nothing_is_saved(self):
        with self.assertRaises(CommandError) as raised:
            self._load([entry(), entry(name="Bomber Jacket", image_url="/media/products/missing.jpg")])
        print("   missing picture ->", raised.exception)
        self.assertEqual(Product.objects.count(), 0)

    def test_invalid_entries_are_reported_and_nothing_is_saved(self):
        invalid = [
            entry(colors=["Black"]),
            entry(sizes="M"),
            entry(price="free"),
            entry(stock_quantity=-5),
            entry(name=""),
            entry(stock_quantity="many"),
            "not an object",
        ]
        for item in invalid:
            with self.assertRaises(CommandError) as raised:
                self._load([entry(), item])
            print("   rejected ->", str(raised.exception)[:110])
            self.assertEqual(Product.objects.count(), 0)

    def test_missing_field_is_reported(self):
        broken = entry()
        del broken["price"]
        with self.assertRaises(CommandError) as raised:
            self._load([broken])
        print("   missing field ->", raised.exception)

    def test_unreadable_file_is_reported(self):
        with self.assertRaises(CommandError):
            call_command("load_products", str(self.folder / "nope.json"), stdout=StringIO())
