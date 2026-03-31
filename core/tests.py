from django.test import TestCase, override_settings
from django.urls import reverse
from core.models import SiteSettings, Category, Product, Feature, HowStep, Testimonial, FooterLink

# Patch Django Context copy for Python 3.14
from django.template.context import Context, BaseContext
def _patched_copy(self):
    duplicate = Context()
    duplicate.dicts = self.dicts[:]
    duplicate.template = self.template
    return duplicate
Context.__copy__ = _patched_copy

class CoreModelsTestCase(TestCase):
    def test_site_settings_singleton(self):
        # Create a setting
        settings_1 = SiteSettings(company_name="First")
        settings_1.save()
        
        # Create another setting
        settings_2 = SiteSettings(company_name="Second")
        settings_2.save()
        
        # There should still be only 1
        self.assertEqual(SiteSettings.objects.count(), 1)
        self.assertEqual(SiteSettings.objects.first().company_name, "Second")
        
        # Test classmethod load
        loaded_settings = SiteSettings.load()
        self.assertEqual(loaded_settings.company_name, "Second")
        self.assertEqual(loaded_settings.pk, 1)

    def test_product_properties(self):
        cat = Category.objects.create(name="Fruits", slug="fruits")
        
        # Normal price
        p1 = Product.objects.create(name="Apple", category=cat, price="Rs. 100/kg", description="Sweet apples")
        self.assertEqual(p1.price_main, "Rs. 100")
        self.assertEqual(p1.price_unit, "kg")
        
        # Price without slash
        p2 = Product.objects.create(name="Banana", category=cat, price="Rs. 50", description="Yellow bananas")
        self.assertEqual(p2.price_main, "Rs. 50")
        self.assertEqual(p2.price_unit, "unit")
        
        # Multiple slashes
        p3 = Product.objects.create(name="Mango", category=cat, price="Rs. 200/kg/box", description="Juicy mangoes")
        self.assertEqual(p3.price_main, "Rs. 200")
        self.assertEqual(p3.price_unit, "kg/box")

@override_settings(ALLOWED_HOSTS=['testserver'], STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class CoreViewsTestCase(TestCase):
    def setUp(self):
        self.cat1 = Category.objects.create(name="Fruits", slug="fruits")
        self.cat2 = Category.objects.create(name="Vegetables", slug="vegetables")
        self.p1 = Product.objects.create(name="Apple", category=self.cat1, price="Rs. 100/kg", description="Apples", is_active=True)
        self.p2 = Product.objects.create(name="Carrot", category=self.cat2, price="Rs. 50/kg", description="Carrots", is_active=True)
        self.p3 = Product.objects.create(name="Hidden", category=self.cat1, price="Rs. 10/kg", description="Hidden", is_active=False)

    def test_home_view(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Apple")
        self.assertContains(response, "Carrot")
        self.assertNotContains(response, "Hidden")

    def test_products_api(self):
        # All
        response = self.client.get(reverse('products-api'))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['products']), 2)

        # Filter by fruits
        response = self.client.get(reverse('products-api'), {'category': 'fruits'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['products']), 1)
        self.assertEqual(data['products'][0]['name'], "Apple")
        self.assertEqual(data['products'][0]['category'], "Fruits")

        # Filter by non-existent
        response = self.client.get(reverse('products-api'), {'category': 'meat'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['products']), 0)
