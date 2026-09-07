"""
core/models.py
All website content is managed here and editable via Django Admin.
"""
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.db import models
from django.core.files.base import ContentFile
from django.db.models.signals import post_save, post_delete
from django.core.cache import cache
from django.utils.html import escape
from django.utils.safestring import mark_safe
from PIL import Image
from io import BytesIO
import logging
import os
import re

logger = logging.getLogger(__name__)

# ── CACHE KEYS ────────────────────────────────────────────────────────────────
HOME_CACHE_KEY          = "home_ctx_v1"
SITE_CTX_CACHE_KEY      = "site_ctx_v1"
SITE_SETTINGS_CACHE_KEY = "site_settings"


def _optimize_image(image_field, max_size=(800, 800), quality=85, force_jpeg=False):
    """
    Resize and compress a freshly-uploaded image in-place.
    Only acts when the field has a freshly uploaded file (_file is not None).
    Returns (ContentFile, new_name) on success, or False if skipped/failed.
    """
    if not (image_field and getattr(image_field, '_file', None) is not None):
        return False
    try:
        with Image.open(image_field) as img:
            if img.width > max_size[0] or img.height > max_size[1]:
                img.thumbnail(max_size, Image.Resampling.LANCZOS)
            output = BytesIO()
            ext = os.path.splitext(image_field.name)[1].lower()
            is_png = (ext == '.png') or (img.mode in ('RGBA', 'LA', 'P'))
            if force_jpeg or not is_png:
                if img.mode != 'RGB':
                    img = img.convert('RGB')
                img.save(output, format='JPEG', quality=quality, optimize=True)
                new_name = os.path.splitext(os.path.basename(image_field.name))[0] + '.jpg'
            else:
                # Ensure full transparency is preserved — palette mode ('P')
                # loses alpha on re-save unless converted to RGBA first
                if img.mode in ('P', 'LA'):
                    img = img.convert('RGBA')
                img.save(output, format='PNG', optimize=True)
                new_name = os.path.basename(image_field.name)
            output.seek(0)
            return ContentFile(output.read()), new_name
    except Exception:
        logger.exception("_optimize_image failed for %r", image_field.name)
        return False


# ── DEVICE CHOICES (shared by HeroVideo and HeroPhoto) ───────────────────────
DEVICE_ALL     = "all"
DEVICE_DESKTOP = "desktop"
DEVICE_MOBILE  = "mobile"
DEVICE_CHOICES = [
    (DEVICE_ALL,     "All devices"),
    (DEVICE_DESKTOP, "Desktop only"),
    (DEVICE_MOBILE,  "Mobile only (≤768px)"),
]

# ── STAR RATING CHOICES (shared by Testimonial and FeedbackSubmission) ────────
STARS = [(i, "★" * i) for i in range(1, 6)]


class SiteSettings(models.Model):
    """
    Global site settings — only ONE row should exist (singleton).
    Controls everything from the logo to social links to contact info.
    """
    # ── BRAND ────────────────────────────────────────────────────────────────
    company_name      = models.CharField(max_length=100, default="Falfruit")
    company_tagline   = models.CharField(max_length=200, default="Premium Fresh Produce")
    logo              = models.ImageField(upload_to="logos/", blank=True, null=True,
                                          help_text="Upload SVG or PNG logo (recommended: transparent background)")
    logo_alt_text     = models.CharField(max_length=100, default="Falfruit Logo")
    show_logo_image   = models.BooleanField(default=True,
                                          help_text="Show the logo image in the navbar.")
    show_logo_text    = models.BooleanField(default=True,
                                          help_text="Show the company name text in the navbar.")
    logo_pill_shape   = models.BooleanField(default=True,
                                          help_text="Show the circular pill container in the navbar. Uncheck to hide it completely.")
    favicon           = models.ImageField(upload_to="logos/", blank=True, null=True,
                                          help_text="32×32 or 64×64 .ico / .png")

    # ── HERO SECTION ─────────────────────────────────────────────────────────
    hero_badge_text   = models.CharField(max_length=80, default="Nepal's Freshest Choice")
    hero_headline     = models.CharField(max_length=120, default="Nature's Finest,\nDelivered Fresh",
                                         help_text="Use \\n to add a line break. e.g. Nature's Finest,\\nDelivered Fresh")
    hero_headline_em  = models.CharField(max_length=60, default="Fresh",
                                         help_text="Word(s) shown in italic accent colour in the headline")
    hero_description  = models.TextField(default="Premium fruits sourced directly from the best farms. "
                                         "We deliver freshness to your doorstep — every single day.")
    hero_cta_primary  = models.CharField(max_length=60, default="Shop Now")
    hero_cta_secondary= models.CharField(max_length=60, default="About Us")
    hero_image        = models.ImageField(upload_to="hero/", blank=True, null=True,
                                          help_text="Upload a high-quality photo (JPG/PNG). Shown when videos are off or none uploaded.")
    hero_video_enabled= models.BooleanField(default=True,
                                          help_text="Switch OFF to stop playing videos and show the photo instead.")
    stat_1_num        = models.CharField(max_length=20, blank=True, default="", help_text="e.g. 500+")
    stat_1_label      = models.CharField(max_length=40, blank=True, default="", help_text="e.g. Happy Customers — leave blank to hide")
    stat_2_num        = models.CharField(max_length=20, blank=True, default="", help_text="e.g. 50+")
    stat_2_label      = models.CharField(max_length=40, blank=True, default="", help_text="e.g. Farm Partners — leave blank to hide")
    stat_3_num        = models.CharField(max_length=20, blank=True, default="", help_text="e.g. Daily")
    stat_3_label      = models.CharField(max_length=40, blank=True, default="", help_text="e.g. Fresh Delivery — leave blank to hide")

    # ── MARQUEE ──────────────────────────────────────────────────────────────
    marquee_text      = models.TextField(
        default="Farm Fresh Daily · Free Delivery Available · Same Day Dispatch · "
                "100% Natural · Seasonal Specials · Bulk Orders Welcome",
        help_text="Separate items with ' · '"
    )

    # ── CONTACT / SOCIAL ─────────────────────────────────────────────────────
    whatsapp_number   = models.CharField(max_length=20, default="9779800000000",
                                         help_text="Include country code, no + or spaces. e.g. 9779800000000")
    facebook_url      = models.URLField(default="https://www.facebook.com/yourpage")
    instagram_url     = models.URLField(blank=True, default="")
    tiktok_url        = models.URLField(blank=True, default="",
                                         help_text="Full TikTok profile URL (e.g. https://www.tiktok.com/@falfruit).")
    phone_display     = models.CharField(max_length=30, default="+977 980-0000000")
    address           = models.CharField(max_length=200, default="Kathmandu, Nepal")
    email             = models.EmailField(blank=True, default="")

    # ── FOOTER ───────────────────────────────────────────────────────────────
    footer_tagline    = models.CharField(
        max_length=160,
        default="Premium fresh produce delivered with care. Farm to table, the way it should be.",
        help_text=(
            "Short paragraph under the footer logo. Aim for 90–140 characters "
            "(one or two short sentences). Under 60 looks empty next to the "
            "link columns; over 140 wraps to 4+ lines on a phone. "
            "This is a sentence about the business, NOT the address — the "
            "address already appears in the Contact column."
        ),
    )
    copyright_text    = models.CharField(max_length=200, default="© 2025 Falfruit. All rights reserved.")
    footer_note       = models.CharField(max_length=100, default="Made with 💚 for freshness lovers")
    footer_logo       = models.ImageField(upload_to="logos/", blank=True, null=True,
                                         help_text="Optional separate logo for the footer. If blank, the main logo is used.")
    show_footer_logo_text = models.BooleanField(default=True,
                                         help_text="Show the company name text next to the footer logo. Uncheck to show only the logo image.")

    # ── PROPERTIES ───────────────────────────────────────────────────────────
    @property
    def formatted_hero_headline(self):
        text = escape(self.hero_headline)
        if self.hero_headline_em:
            em_text = escape(self.hero_headline_em)
            text = text.replace(em_text, f"<em>{em_text}</em>", 1)
        return mark_safe(text.replace("\n", "<br>\n"))

    @property
    def whatsapp_clean(self):
        return re.sub(r'\D', '', self.whatsapp_number)

    # ── SEO ──────────────────────────────────────────────────────────────────
    meta_title        = models.CharField(max_length=80, default="Online Fruit Delivery in Kathmandu, Lalitpur & Bhaktapur | Falfruit")
    meta_description  = models.CharField(max_length=200,
                                          default="Falfruit Nepal delivers fresh, farm-sourced fruits straight to your door in Kathmandu. Same-day delivery. Order online now.")
    meta_keywords     = models.CharField(max_length=300, blank=True,
                                          default="Falfruit Nepal, fresh fruits Kathmandu, fruit delivery Nepal, online fruit shop Kathmandu, farm fresh fruits Nepal")

    # ── SUB-PAGE HEROES ──────────────────────────────────────────────────────
    contact_hero = models.ImageField(upload_to="heroes/", blank=True, null=True,
                                     help_text="Hero background for Branch & Contact page. Landscape 1920×1080 recommended.")
    info_hero    = models.ImageField(upload_to="heroes/", blank=True, null=True,
                                     help_text="Hero background for Delivery & FAQ page. Landscape 1920×1080 recommended.")

    # ── LOGIN PAGE ───────────────────────────────────────────────────────────
    login_bg = models.ImageField(upload_to="login/", blank=True, null=True,
                                 help_text="Background photo for the login/register page. Landscape, 1920×1080 recommended.")

    # ── ANALYTICS ────────────────────────────────────────────────────────────
    ga4_measurement_id = models.CharField(
        max_length=30, blank=True, default="",
        help_text="Google Analytics 4 Measurement ID (e.g. G-XXXXXXXXXX). Leave blank to disable."
    )

    # ── ORDER NOTIFICATIONS ──────────────────────────────────────────────────
    enable_order_notifications = models.BooleanField(
        default=False,
        help_text="Send an email notification whenever a new order is placed."
    )
    notification_emails = models.TextField(
        blank=True, default="",
        help_text="Comma-separated email addresses to receive order notifications. e.g. owner@falfruit.com, manager@falfruit.com"
    )
    smtp_email = models.EmailField(
        blank=True,
        verbose_name="Gmail Address",
        help_text="Your Gmail address for sending notifications."
    )
    smtp_password = models.CharField(
        max_length=200, blank=True,
        verbose_name="Gmail App Password",
        help_text="16-character app password from Google (not your regular password)."
    )

    # ── ERROR NOTIFICATIONS ──────────────────────────────────────────────────
    enable_error_notifications = models.BooleanField(
        default=False,
        help_text="Email the developer when the site crashes or a customer's browser reports a JavaScript error.",
    )
    error_notification_emails = models.TextField(
        blank=True, default="",
        help_text="Comma-separated developer email(s) that should receive error alerts. "
                  "Uses the same Gmail address/password above.",
    )

    class Meta:
        verbose_name        = "Site Settings"
        verbose_name_plural = "Site Settings"

    def __str__(self):
        return f"Settings — {self.company_name}"

    def save(self, *args, **kwargs):
        field_configs = {
            'logo':         {'max_size': (800, 800),   'quality': 90, 'force_jpeg': False},
            'footer_logo':  {'max_size': (800, 800),   'quality': 90, 'force_jpeg': False},
            'favicon':      {'max_size': (512, 512),   'quality': 90, 'force_jpeg': False},
            'hero_image':   {'max_size': (1920, 1080), 'quality': 90, 'force_jpeg': False},
            'contact_hero': {'max_size': (1920, 1080), 'quality': 88, 'force_jpeg': True},
            'info_hero':    {'max_size': (1920, 1080), 'quality': 88, 'force_jpeg': True},
            'login_bg':     {'max_size': (1920, 1080), 'quality': 88, 'force_jpeg': True},
        }
        for field_name, cfg in field_configs.items():
            result = _optimize_image(
                getattr(self, field_name),
                max_size=cfg['max_size'],
                quality=cfg['quality'],
                force_jpeg=cfg['force_jpeg'],
            )
            if result:
                content, new_name = result
                # Use basename to prevent recursive directory nesting via upload_to
                content.name = new_name
                setattr(self, field_name, content)

        self.pk = 1  # enforce singleton
        super().save(*args, **kwargs)
        cache.delete(SITE_SETTINGS_CACHE_KEY)

    @classmethod
    def load(cls):
        obj = cache.get(SITE_SETTINGS_CACHE_KEY)
        if not obj:
            obj, _ = cls.objects.get_or_create(pk=1)
            cache.set(SITE_SETTINGS_CACHE_KEY, obj, 3600)
        return obj


# ── HERO VIDEOS ──────────────────────────────────────────────────────────────

class HeroVideo(models.Model):
    """Multiple background videos for the hero section — played randomly."""

    video  = models.FileField(upload_to="hero/videos/",
                              help_text="MP4 file. Portrait videos are auto-rotated to landscape.")
    label  = models.CharField(max_length=100, blank=True, help_text="Internal label only (e.g. 'Farm sunrise')")
    device = models.CharField(max_length=10, choices=DEVICE_CHOICES, default=DEVICE_ALL,
                              help_text="Serve this video only to the selected device type. Upload a smaller compressed MP4 for Mobile.")
    playback_speed = models.FloatField(
        default=1.0,
        validators=[MinValueValidator(0.25), MaxValueValidator(2.0)],
        help_text="How fast this clip plays. 1 = normal, 0.5 = half speed (calm, "
                  "dreamy), 2 = double. Between 0.25 and 2.",
    )
    hold_last_frame = models.BooleanField(
        default=False,
        help_text="Play once, then freeze on the last frame until the visitor "
                  "reloads. Use this for a clip with a one-off action — someone "
                  "dropping berries into a bowl looks silly on a loop, because "
                  "they drop, and drop, and drop again. Leave unticked to loop.",
    )
    is_active = models.BooleanField(default=True)
    order  = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]
        verbose_name = "Hero Video"
        verbose_name_plural = "Hero Videos"

    def __str__(self):
        return self.label or f"Video #{self.pk}"

    def clean(self):
        # A background loop must stay small — one oversized upload makes the
        # homepage take 10+ seconds on Nepali connections. 10MB is generous
        # (a 720p 20-second loop compresses to 1-2MB).
        from django.core.exceptions import ValidationError
        try:
            size = self.video.size if self.video else 0
        except Exception:
            return  # file missing on disk — don't block unrelated edits
        if size > 10 * 1024 * 1024:
            raise ValidationError({
                "video": (
                    f"This video is {size // (1024 * 1024)}MB — too heavy for a web "
                    "background. Compress it to under 10MB (720p, ~20s loop) and re-upload."
                )
            })


# ── HERO PHOTOS ──────────────────────────────────────────────────────────────

class HeroPhoto(models.Model):
    """Multiple background photos for the hero section — cycled randomly when video is off."""

    photo     = models.ImageField(upload_to="hero/photos/",
                                  help_text="JPG/PNG. Auto-optimised to 1920×1080 max.")
    label     = models.CharField(max_length=100, blank=True, help_text="Internal label only")
    device    = models.CharField(max_length=10, choices=DEVICE_CHOICES, default=DEVICE_ALL)
    is_active = models.BooleanField(default=True)
    order     = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]
        verbose_name = "Hero Photo"
        verbose_name_plural = "Hero Photos"

    def __str__(self):
        return self.label or f"Photo #{self.pk}"

    def save(self, *args, **kwargs):
        original_name = self.photo.name if self.photo else None
        result = _optimize_image(self.photo, max_size=(1920, 1080), quality=88, force_jpeg=True)
        if result:
            content, new_name = result
            self.photo.save(new_name, content, save=False)
            # The original upload was replaced by a processed copy — delete it so it doesn't orphan
            if original_name and original_name != self.photo.name:
                self.photo.storage.delete(original_name)
        super().save(*args, **kwargs)


# ── PRODUCTS ─────────────────────────────────────────────────────────────────

class Category(models.Model):
    TYPE_CHOICES = [
        ("local",    "Local"),
        ("imported", "Imported"),
    ]

    name  = models.CharField(max_length=60)
    slug  = models.SlugField(unique=True)
    order = models.PositiveSmallIntegerField(default=0)

    # ── CARD PILL (the little tag shown above a product's name) ────────────────
    icon       = models.CharField(
        max_length=8, blank=True, default="",
        help_text="Optional emoji on the pill, e.g. 🍎 🥭 🍇. Leave blank for none.")
    pill_color = models.CharField(
        max_length=7, blank=True, default="",
        validators=[RegexValidator(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$",
                    "Enter a hex colour like #0b4d2e (or leave blank).")],
        help_text="Pill background as a hex code, e.g. #0b4d2e. Blank = default green. "
                  "Text colour (black/white) is chosen automatically for readability.")

    # ── RICH CONTENT ──────────────────────────────────────────────────────────
    description    = models.TextField(blank=True, default="",
                                      help_text="Rich paragraph about this category, shown on the category page.")
    story          = models.TextField(blank=True, default="",
                                      help_text="Sourcing story or origin note, e.g. 'Handpicked from Dolakha farms'")
    best_for       = models.CharField(max_length=200, blank=True, default="",
                                      help_text="Comma-separated tags, e.g. 'juice, diet, kids, gym, snacking'")
    category_type  = models.CharField(max_length=20, choices=TYPE_CHOICES, default="local")
    is_organic     = models.BooleanField(default=False)
    nutrition_note = models.CharField(max_length=200, blank=True, default="",
                                      help_text="e.g. 'High in Vitamin C and fibre'")
    hero_image     = models.ImageField(upload_to="categories/", blank=True, null=True,
                                       help_text="Full-width banner image shown at the top of the category page.")
    cover_image    = models.ImageField(upload_to="categories/", blank=True, null=True,
                                       help_text="Card thumbnail shown on category/product listing pages.")

    # ── SEO ──────────────────────────────────────────────────────────────────
    meta_title       = models.CharField(max_length=80, blank=True, default="",
                                        help_text="Custom page title for SEO. Leave blank to auto-generate.")
    meta_description = models.CharField(max_length=200, blank=True, default="",
                                        help_text="Custom meta description for SEO. Leave blank to auto-generate.")

    class Meta:
        verbose_name        = "Product Category"
        verbose_name_plural = "Product Categories"
        ordering = ["order", "name"]

    @property
    def pill_fg(self):
        """Readable text colour for the pill: white on dark backgrounds, near-black
        on light ones. Uses W3C relative-luminance so any hex the owner picks stays
        legible without them thinking about contrast."""
        h = (self.pill_color or "").lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) != 6:
            return "#ffffff"  # default green pill → white text
        try:
            r, g, b = (int(h[i:i+2], 16) / 255 for i in (0, 2, 4))
        except ValueError:
            return "#ffffff"
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        return "#111111" if lum > 0.6 else "#ffffff"

    def __str__(self):
        return self.name

    @property
    def best_for_list(self):
        return [t.strip() for t in self.best_for.split(",") if t.strip()]

    def save(self, *args, **kwargs):
        for field, kw in (
            (self.cover_image, {"max_size": (800, 600),   "quality": 85, "force_jpeg": True}),
            (self.hero_image,  {"max_size": (1920, 1080), "quality": 88, "force_jpeg": True}),
        ):
            result = _optimize_image(field, **kw)
            if result:
                content, new_name = result
                field.save(new_name, content, save=False)
        super().save(*args, **kwargs)
        cache.delete(HOME_CACHE_KEY)


class ProductBadge(models.Model):
    """A reusable badge (the little tag on a product image). The owner creates
    these — name, emoji, colour — instead of being stuck with Fresh/Sale/New."""
    label      = models.CharField(max_length=24, help_text="Text on the badge, e.g. 'Organic', 'Best Seller'.")
    icon       = models.CharField(max_length=8, blank=True, default="",
                                  help_text="Optional emoji, e.g. 🌱 🔥 ✨ 🥭.")
    color      = models.CharField(max_length=7, blank=True, default="",
                                  validators=[RegexValidator(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$",
                                              "Enter a hex colour like #d2691e (or leave blank).")],
                                  help_text="Badge background as a hex code. Blank = default rust. "
                                            "Text colour is auto-chosen for readability.")
    is_active  = models.BooleanField(default=True)
    order      = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "label"]
        verbose_name = "Badge"
        verbose_name_plural = "Badges"

    def __str__(self):
        return f"{self.icon} {self.label}".strip()

    @property
    def text_color(self):
        """White on dark badges, near-black on light ones (W3C luminance)."""
        h = (self.color or "").lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) != 6:
            return "#ffffff"
        try:
            r, g, b = (int(h[i:i+2], 16) / 255 for i in (0, 2, 4))
        except ValueError:
            return "#ffffff"
        return "#111111" if (0.2126 * r + 0.7152 * g + 0.0722 * b) > 0.6 else "#ffffff"


class Product(models.Model):
    BADGE_CHOICES = [
        ("", "None"),
        ("fresh", "🌱 Fresh"),
        ("sale",  "🔥 Sale"),
        ("new",   "✨ New"),
    ]
    TYPE_CHOICES = [
        ("",        "Unspecified"),
        ("local",   "🌱 Local"),
        ("imported","🌍 Imported"),
        ("organic", "🌿 Organic"),
    ]

    name      = models.CharField(max_length=100)
    category  = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="products")
    image     = models.ImageField(upload_to="products/", blank=True, null=True,
                                  help_text="Upload product photo")
    emoji     = models.CharField(max_length=10, default="🍎", blank=True,
                                  help_text="Legacy emoji (fallback if no image)")
    price     = models.PositiveIntegerField(default=100,
                                  help_text="Price in Rs. (whole number, e.g. 350)")
    unit      = models.CharField(max_length=30, default="kg",
                                  help_text="Unit label shown after price, e.g. 'kg', 'punnet', 'piece'")
    description = models.TextField(help_text="Short product description shown on card")
    badge     = models.CharField(max_length=10, choices=BADGE_CHOICES, blank=True, default="")
    custom_badge = models.ForeignKey(
        "ProductBadge", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="products",
        help_text="Pick a badge you created in the Badges section. This REPLACES "
                  "the basic badge above. Leave blank for none.")
    is_available = models.BooleanField(default=True, help_text="Uncheck for 'Out of Stock'")
    is_active = models.BooleanField(default=True)
    order     = models.PositiveSmallIntegerField(default=0,
                                                  help_text="Lower number = shown first")
    # ── ENHANCED PRODUCT FIELDS ───────────────────────────────────────────────
    freshness_note = models.CharField(
        max_length=120, blank=True, default="",
        help_text="Short freshness note shown on card, e.g. 'Sourced this morning from Dhading'",
    )
    best_for = models.CharField(
        max_length=100, blank=True, default="",
        help_text="Comma-separated use tags shown on card, e.g. 'juice, diet, kids, gym'",
    )
    product_type = models.CharField(
        max_length=10, choices=TYPE_CHOICES, blank=True, default="",
        help_text="Origin type shown as a filter badge.",
    )
    is_popular = models.BooleanField(
        default=False,
        help_text="Mark as Popular — shown first in recommendations.",
    )

    auto_price = models.BooleanField(
        default=False,
        help_text="When checked, price is automatically calculated from the ingredient recipe and adjustments configured below.",
    )
    slug = models.SlugField(
        max_length=120, blank=True, default="",
        help_text="URL-safe identifier. Auto-filled from name if left blank.",
    )
    long_description = models.TextField(
        blank=True, default="",
        help_text="Full product description shown on the detail page.",
    )
    nutrition_info = models.TextField(
        blank=True, default="",
        help_text="Nutrition info for the detail page, e.g. 'Calories: 52kcal per 100g, Vitamin C: 89% DV'",
    )

    # ── SEO ──────────────────────────────────────────────────────────────────
    meta_title = models.CharField(
        max_length=80, blank=True, default="",
        help_text="Custom page title for SEO. Leave blank to auto-generate.",
    )
    meta_description = models.CharField(
        max_length=200, blank=True, default="",
        help_text="Custom meta description for SEO. Leave blank to auto-generate.",
    )

    def calculate_recipe_price(self):
        """
        Sum ingredient lines, then apply PriceAdjustment rows in order.
        Returns final price rounded to the nearest integer (minimum 0).
        """
        from decimal import Decimal
        running = Decimal(0)

        # Step 1 — ingredient lines
        for ing in self.ingredients.select_related("source_product").order_by("order"):
            running += (Decimal(str(ing.source_product.price)) * ing.quantity) + ing.fixed_cost

        # Step 2 — adjustments in sequence
        for adj in self.adjustments.select_related("source_product").order_by("order"):
            t = adj.adjust_type
            if t == "fixed_add":
                running += adj.value
            elif t == "fixed_sub":
                running -= adj.value
            elif t == "pct_total_add":
                running += running * adj.value / Decimal(100)
            elif t == "pct_total_sub":
                running -= running * adj.value / Decimal(100)
            elif t == "pct_ing_add" and adj.source_product:
                running += Decimal(str(adj.source_product.price)) * adj.value / Decimal(100)
            elif t == "pct_ing_sub" and adj.source_product:
                running -= Decimal(str(adj.source_product.price)) * adj.value / Decimal(100)

        return max(0, int(round(running)))

    def save(self, *args, **kwargs):
        # Auto-generate slug from name if blank
        if not self.slug:
            from django.utils.text import slugify
            base = slugify(self.name) or f"product-{self.pk or 'new'}"
            slug = base
            n = 1
            while Product.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug

        # Recalculate price from recipe before saving if auto_price is on
        if self.auto_price and self.pk:
            try:
                self.price = self.calculate_recipe_price()
            except Exception:
                logger.exception("calculate_recipe_price failed for product pk=%s", self.pk)

        original_name = self.image.name if self.image else None
        result = _optimize_image(self.image, max_size=(1024, 1024), quality=80, force_jpeg=True)
        if result:
            content, new_name = result
            self.image.save(new_name, content, save=False)
            # The original upload was replaced by a processed copy — delete it so it doesn't orphan
            if original_name and original_name != self.image.name:
                self.image.storage.delete(original_name)
        super().save(*args, **kwargs)

    class Meta:
        verbose_name        = "Store Product"
        verbose_name_plural = "Store Products"
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    @property
    def price_main(self):
        return f"Rs. {self.price}"

    @property
    def price_unit(self):
        return self.unit


# ── RECIPE PRICING ────────────────────────────────────────────────────────────

class RecipeIngredient(models.Model):
    """
    One ingredient line inside a product's recipe.
    Cost contribution = (source_product.price × quantity) + fixed_cost.
    """
    product        = models.ForeignKey(Product, on_delete=models.CASCADE,
                                        related_name="ingredients")
    source_product = models.ForeignKey(Product, on_delete=models.CASCADE,
                                        related_name="used_in_recipes",
                                        help_text="Product whose price is used as the unit cost")
    quantity       = models.DecimalField(max_digits=10, decimal_places=3, default=1,
                                          help_text="Quantity multiplied by source product price")
    fixed_cost     = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                          help_text="Extra fixed Rs. cost added on top of quantity × price")
    order          = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering            = ["order"]
        verbose_name        = "Recipe Ingredient"
        verbose_name_plural = "Recipe Ingredients"

    def __str__(self):
        return f"{self.source_product.name} × {self.quantity}"


class PriceAdjustment(models.Model):
    """
    Post-ingredient adjustment applied to the running total in order sequence.
    """
    ADJUST_CHOICES = [
        ("fixed_add",      "+ Fixed Rs. amount"),
        ("fixed_sub",      "− Fixed Rs. amount"),
        ("pct_total_add",  "+ % of running total"),
        ("pct_total_sub",  "− % of running total"),
        ("pct_ing_add",    "+ % of ingredient price"),
        ("pct_ing_sub",    "− % of ingredient price"),
    ]

    product        = models.ForeignKey(Product, on_delete=models.CASCADE,
                                        related_name="adjustments")
    label          = models.CharField(max_length=100,
                                       help_text="e.g. 'Packaging', 'Markup', 'Discount'")
    adjust_type    = models.CharField(max_length=20, choices=ADJUST_CHOICES, default="fixed_add")
    value          = models.DecimalField(max_digits=10, decimal_places=2,
                                          help_text="Rs. amount or percentage number")
    source_product = models.ForeignKey(Product, on_delete=models.SET_NULL,
                                        null=True, blank=True,
                                        related_name="pct_adjustments",
                                        help_text="Only used for '% of ingredient price' types — ignored otherwise")
    order          = models.PositiveIntegerField(default=0,
                                                  help_text="Lower = applied earlier in the calculation sequence")

    class Meta:
        ordering            = ["order"]
        verbose_name        = "Price Adjustment"
        verbose_name_plural = "Price Adjustments"

    def __str__(self):
        return f"{self.label} ({self.get_adjust_type_display()})"


# ── WHY US FEATURES ──────────────────────────────────────────────────────────

# ── HOW IT WORKS STEPS ────────────────────────────────────────────────────────

class HowStep(models.Model):
    number = models.PositiveSmallIntegerField(default=1)
    icon   = models.CharField(max_length=10, default="📱")
    title  = models.CharField(max_length=80)
    text   = models.TextField()

    class Meta:
        verbose_name        = "How It Works Step"
        verbose_name_plural = "How It Works Steps"
        ordering = ["number"]

    def __str__(self):
        return f"Step {self.number}: {self.title}"


# ── TESTIMONIALS ─────────────────────────────────────────────────────────────

class Testimonial(models.Model):
    author_name  = models.CharField(max_length=80)
    author_location = models.CharField(max_length=80, default="Kathmandu")
    avatar_initials = models.CharField(max_length=3, default="A",
                                        help_text="1-2 initials shown in avatar circle")
    stars        = models.PositiveSmallIntegerField(choices=STARS, default=5)
    text         = models.TextField()
    is_active    = models.BooleanField(default=True)
    order        = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name        = "Customer Testimonial"
        verbose_name_plural = "Customer Testimonials"
        ordering = ["order"]

    def __str__(self):
        return f"{self.author_name} — {self.stars}★"


# ── FEEDBACK SUBMISSIONS ──────────────────────────────────────────────────────

class FeedbackSubmission(models.Model):
    name       = models.CharField(max_length=80)
    phone      = models.CharField(max_length=20)
    stars      = models.PositiveSmallIntegerField(choices=STARS, default=5)
    message    = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_approved= models.BooleanField(default=False)

    class Meta:
        verbose_name        = "Feedback Submission"
        verbose_name_plural = "Feedback Submissions"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} — {self.stars}★"

    def approve(self):
        """Approve and push to live Testimonials."""
        Testimonial.objects.get_or_create(
            author_name=self.name,
            text=self.message,
            defaults={
                "stars": self.stars,
                "avatar_initials": self.name[:2].upper(),
                "is_active": True,
                "order": 0,
            }
        )
        self.is_approved = True
        self.save()


# ── FOOTER NAV LINKS ─────────────────────────────────────────────────────────

class FooterLink(models.Model):
    COLUMN_CHOICES = [
        ("quick", "Quick Links"),
        ("products", "Products"),
        ("contact", "Contact"),
    ]
    column    = models.CharField(max_length=20, choices=COLUMN_CHOICES, default="quick")
    label     = models.CharField(max_length=80)
    url       = models.CharField(max_length=200, default="#")
    order     = models.PositiveSmallIntegerField(default=0)
    open_new_tab = models.BooleanField(default=False)

    class Meta:
        verbose_name        = "Custom Footer Link"
        verbose_name_plural = "Custom Footer Links"
        ordering = ["column", "order"]

    def __str__(self):
        return f"[{self.column}] {self.label}"


# ── BRANCHES ─────────────────────────────────────────────────────────────────

class Branch(models.Model):
    name              = models.CharField(max_length=100)
    address           = models.CharField(max_length=255)
    phone             = models.CharField(max_length=50, blank=True, default="",
                                         help_text="Optional. Leave blank if this shop has no direct line.")
    show_phone        = models.BooleanField(default=True,
                                            help_text="Uncheck to hide the phone number on the website without deleting it.")
    google_maps_link  = models.URLField(blank=True, null=True, help_text="Link to Google Maps location")
    operating_hours   = models.CharField(max_length=200, default="Sun-Fri: 9AM - 7PM, Sat: 10AM - 5PM")
    is_active         = models.BooleanField(default=True)
    order             = models.PositiveSmallIntegerField(default=0, help_text="Lower number = shown first")

    class Meta:
        verbose_name        = "Physical Branch"
        verbose_name_plural = "Physical Branches"
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class BranchDetail(models.Model):
    """Custom key-value details for branches like Email, Secondary Phone, etc."""
    branch    = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="details")
    icon      = models.CharField(max_length=10, default="🔹", help_text="Emoji icon")
    label     = models.CharField(max_length=50, help_text="e.g. 'Email' or 'Direct Line'")
    value     = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    order     = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name        = "Branch Detail"
        verbose_name_plural = "Branch Details"
        ordering = ["order"]

    def __str__(self):
        return f"{self.label}: {self.value}"


class Order(models.Model):
    """
    Optional model to track orders in the admin.
    Can be used to log orders sent via WhatsApp for historical records.
    """
    STATUS_CHOICES = [
        ("pending", "⏳ Pending"),
        ("confirmed", "✅ Confirmed"),
        ("delivered", "🚚 Delivered"),
        ("cancelled", "❌ Cancelled"),
    ]
    customer_name  = models.CharField(max_length=100)
    customer_phone = models.CharField(max_length=20)
    customer_country_code = models.CharField(
        max_length=6, blank=True, default="+977",
        help_text="Dial code the customer selected at checkout. Needed to build "
                  "the same account key their login uses — a +91 number and a "
                  "+977 number can share the same 10 digits.",
    )
    delivery_address = models.TextField(
        blank=True, default="",
        help_text="Where to deliver. Shown as 'Location:' in the order summary.",
    )
    items_summary  = models.TextField(
        blank=True, default="",
        help_text="Summary of items ordered. Auto-generated from item rows when they exist.",
    )
    total_price    = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status         = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    is_active      = models.BooleanField(default=True, help_text="Checked means order is live/not archived")
    created_at     = models.DateTimeField(auto_now_add=True)
    branch         = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="customer_orders",
                                        help_text="Branch handling this order")
    order_code     = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    user           = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="orders",
                                        help_text="Linked registered user (if logged in when ordering)")
    status_updated_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Timestamp of the last status change.",
    )
    discount_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text="Discount applied in Rs. via promo code.",
    )
    promo_code = models.ForeignKey(
        "PromoCode", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders",
        help_text="Promo code applied at checkout, if any.",
    )

    # ── INTERNAL (staff only — NEVER rendered on the customer order page) ──────
    admin_note  = models.TextField(
        blank=True, default="",
        help_text="Internal narration for staff only — the customer never sees this. "
                  "Use it to record why an order was cancelled, delivery remarks, etc.")
    bill_number = models.CharField(
        max_length=50, blank=True, default="",
        help_text="Internal bill / invoice reference. Staff only, not shown to the customer.")

    class Meta:
        verbose_name        = "Customer Order"
        verbose_name_plural = "Customer Orders"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.pk:
            try:
                old = Order.objects.get(pk=self.pk)
                if old.status != self.status:
                    from django.utils import timezone as _tz
                    self.status_updated_at = _tz.now()
            except Order.DoesNotExist:
                pass
        if not self.order_code:
            import secrets
            from django.utils import timezone

            today = timezone.localdate()
            date_str = today.strftime("%Y%m%d")
            # Generate a cryptographically random, unpredictable order code.
            # 6 random bytes → 12 hex chars, take first 8 → 16^8 = 4B possibilities/day.
            for _ in range(10):
                code = secrets.token_hex(4).upper()
                candidate = f"FF-{date_str}-{code}"
                if not Order.objects.filter(order_code=candidate).exists():
                    self.order_code = candidate
                    break
            else:
                # Astronomically unlikely, but guarantee uniqueness with a full UUID fallback
                import uuid
                self.order_code = f"FF-{date_str}-{uuid.uuid4().hex[:8].upper()}"

        super().save(*args, **kwargs)

    def __str__(self):
        return f"Order #{self.id} - {self.customer_name}"

    def rebuild_from_items(self):
        """
        Regenerate items_summary and total_price from structured OrderItem rows.
        The text format must stay exactly what the WhatsApp message and the
        Excel export parser expect. No-op for legacy orders that only carry
        summary text (no item rows).
        """
        items = list(self.items.all())
        if not items:
            return
        normal = [i for i in items if not i.is_addon]
        addons = [i for i in items if i.is_addon]

        lines = []
        for i in normal:
            qty = f"({i.quantity} {i.unit})" if i.unit else f"({i.quantity})"
            lines.append(f"• {i.name} {qty} — Rs. {i.unit_price}")

        text = ""
        if self.delivery_address:
            text += f"Location: {self.delivery_address}\n\n"
        text += "\n".join(lines)
        if addons:
            text += "\n\nAdd-ons:\n" + "\n".join(
                f"• {a.name} — Rs. {a.line_total}" for a in addons
            )

        subtotal = sum(i.line_total for i in items)
        self.items_summary = text
        self.total_price   = max(0, subtotal - int(self.discount_amount or 0))
        self.save(update_fields=["items_summary", "total_price"])


class OrderItem(models.Model):
    """
    One structured line inside an order. Lets the admin build or edit an order
    by picking products and quantities — the total and the summary text are
    recomputed automatically, no manual math or text editing.
    """
    order      = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product    = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Pick a product to auto-fill name, unit and price on save. "
                  "Leave empty for a custom line.",
    )
    name       = models.CharField(max_length=120, blank=True, default="",
                                  help_text="Auto-filled from the product if left blank.")
    unit       = models.CharField(max_length=30, blank=True, default="",
                                  help_text="e.g. kg, punnet. Auto-filled from the product.")
    unit_price = models.PositiveIntegerField(default=0,
                                             help_text="Rs. per unit. Auto-filled from the product if 0.")
    quantity   = models.PositiveIntegerField(default=1)
    is_addon   = models.BooleanField(
        default=False,
        help_text="Tick for charges like Delivery or Packaging — listed under 'Add-ons'.",
    )

    class Meta:
        verbose_name        = "Order Item"
        verbose_name_plural = "Order Items"

    def __str__(self):
        return f"{self.name} × {self.quantity}"

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def save(self, *args, **kwargs):
        # Auto-fill from the linked product so the admin only picks product + qty
        if self.product:
            if not self.name:
                self.name = self.product.name
            if not self.unit and not self.is_addon:
                self.unit = self.product.unit
            if not self.unit_price:
                self.unit_price = self.product.price
        super().save(*args, **kwargs)


# ── PRICING EXTRAS ────────────────────────────────────────────────────────────

class PricingExtra(models.Model):
    """
    Admin-controlled extra pricing items shown as fixed add-ons in the cart.
    Examples: Delivery Charge, Packaging, Gift Wrapping.
    """
    name      = models.CharField(max_length=100, help_text="e.g. 'Delivery Charge' or 'Premium Packaging'")
    price     = models.PositiveIntegerField(help_text="Price in Rs. (whole number)")
    is_active = models.BooleanField(default=True, help_text="Uncheck to hide from the cart without deleting")
    order     = models.PositiveSmallIntegerField(default=0, help_text="Lower number = shown first")

    class Meta:
        verbose_name        = "Cart Add-On / Extra"
        verbose_name_plural = "Cart Add-Ons / Extras"
        ordering = ["order", "name"]

    def __str__(self):
        return f"{self.name} — Rs. {self.price}"


# ── DELIVERY ZONES ────────────────────────────────────────────────────────────

class DeliveryZone(models.Model):
    """
    Admin-managed delivery areas. Only active zones are shown to users.
    Each user picks ONE active zone from their dashboard — used at checkout.
    """
    name        = models.CharField(max_length=100, help_text="e.g. Thamel, Boudha, Lazimpat")
    description = models.TextField(
        blank=True,
        help_text="Optional notes about this area (coverage, timing, landmarks, etc.)",
    )
    is_active   = models.BooleanField(default=True, help_text="Only active zones appear for users to select")
    order       = models.PositiveSmallIntegerField(default=0, help_text="Lower number = shown first")

    class Meta:
        verbose_name        = "Delivery Zone"
        verbose_name_plural = "Delivery Zones"
        ordering            = ["order", "name"]

    def __str__(self):
        return self.name


# ── USER PROFILES ─────────────────────────────────────────────────────────────

class UserProfile(models.Model):
    """Extended profile data for registered site users."""
    user          = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="profile")
    # Top-level "god"/owner flag. Only another god can see or change it (enforced
    # in admin). A user is a god if this is True OR their username is in
    # settings.PROTECTED_SUPERUSERS (the permanent, env-controlled floor).
    is_god        = models.BooleanField(default=False)
    phone         = models.CharField(max_length=20, default="")
    country_code  = models.CharField(max_length=8, default="+977",
                        help_text="International dial code for the phone number, e.g. +977, +1, +91.")
    address       = models.CharField(max_length=300, blank=True, default="",
                        help_text="Legacy default address field.")
    delivery_zone = models.ForeignKey(
        "DeliveryZone", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="user_profiles",
        help_text="The delivery zone this user has selected for their orders.",
    )
    map_link      = models.URLField(
        max_length=500, blank=True, default="",
        help_text="User's personal Google Maps pin URL for exact location (optional).",
    )

    class Meta:
        verbose_name        = "User Profile"
        verbose_name_plural = "User Profiles"

    def __str__(self):
        return self.user.get_full_name() or self.user.username


class SavedAddress(models.Model):
    """User-saved delivery addresses for quick reorder."""
    user       = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="saved_addresses")
    label      = models.CharField(max_length=60, help_text="e.g. Home, Office, Parents'")
    address    = models.CharField(max_length=300)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering            = ["-is_default", "-created_at"]
        verbose_name        = "Saved Address"
        verbose_name_plural = "Saved Addresses"

    def __str__(self):
        return f"{self.label}: {self.address[:60]}"


# ── ABOUT PAGE ───────────────────────────────────────────────────────────────

class AboutPage(models.Model):
    """Singleton — About / Trust page content, fully editable from admin."""
    # ── HERO ─────────────────────────────────────────────────────────────────
    hero_image           = models.ImageField(
        upload_to="about/", blank=True, null=True,
        help_text="Full-width hero background photo. Shown behind the page title.",
    )
    hero_video           = models.FileField(
        upload_to="about/", blank=True, null=True,
        help_text="Hero background video (MP4/WebM). Plays silently on loop. Takes priority over photo if both are set.",
    )
    # ── HERO STAT STRIP (editable — the 3 badges under the title) ──────────────
    # Leave a label blank to hide that stat; blank all three to hide the strip.
    stat_1_num   = models.CharField(max_length=20, blank=True, default="5+ Years")
    stat_1_label = models.CharField(max_length=40, blank=True, default="Growing with You",
                        help_text="Leave blank to hide this stat.")
    stat_2_num   = models.CharField(max_length=20, blank=True, default="12k+")
    stat_2_label = models.CharField(max_length=40, blank=True, default="Delivered Orders",
                        help_text="Leave blank to hide this stat.")
    stat_3_num   = models.CharField(max_length=20, blank=True, default="40+")
    stat_3_label = models.CharField(max_length=40, blank=True, default="Partner Farms",
                        help_text="Leave blank to hide this stat.")
    # ── CONTENT ──────────────────────────────────────────────────────────────
    # ── Feature cards (the 3 photo cards) — labels + descriptions, editable ────
    card_1_label = models.CharField(max_length=40, blank=True, default="Directly From Farmers")
    card_1_desc  = models.CharField(max_length=140, blank=True, default="No middlemen — we buy straight from the source.")
    card_2_label = models.CharField(max_length=40, blank=True, default="Nepal's Best Farms")
    card_2_desc  = models.CharField(max_length=140, blank=True, default="Hand-picked from growers and markets we buy from directly.")
    card_3_label = models.CharField(max_length=40, blank=True, default="Quality Checked")
    card_3_desc  = models.CharField(max_length=140, blank=True, default="Every batch checked before it reaches your door.")
    sourcing_story       = models.TextField(
        default="",
        help_text="Where our fruits come from — farms, sourcing partners, origin story.",
    )
    logistics_text       = models.TextField(
        default="",
        help_text="Delivery speed, freshness handling, cold chain information.",
    )
    quality_pricing_text = models.TextField(
        default="",
        help_text="Why our quality beats the local market and how our pricing compares.",
    )
    visual_paragraph     = models.TextField(
        default="",
        help_text="Text shown alongside the staff / branch / fruit photos block.",
    )
    online_presence_text = models.TextField(
        default="",
        help_text="Online ordering info, social presence, how customers can reach us online.",
    )
    # ── TRUST BULLETS (Section 4 — appears next to the 'Your Trust' photo) ───
    # Each bullet is a bold title + a short supporting line. Leave title blank
    # to hide that bullet. Up to 4 shown; write your own copy in your voice.
    trust_1_title = models.CharField(
        max_length=80, blank=True, default="",
        help_text="Bullet 1 — bold title (e.g. 'Direct from Himalayan farms'). Blank = hide this bullet.",
    )
    trust_1_body  = models.CharField(
        max_length=180, blank=True, default="",
        help_text="Bullet 1 — supporting line (e.g. 'No middlemen, no cold-storage layovers').",
    )
    trust_2_title = models.CharField(
        max_length=80, blank=True, default="",
        help_text="Bullet 2 — bold title. Blank = hide.",
    )
    trust_2_body  = models.CharField(
        max_length=180, blank=True, default="",
        help_text="Bullet 2 — supporting line.",
    )
    trust_3_title = models.CharField(
        max_length=80, blank=True, default="",
        help_text="Bullet 3 — bold title. Blank = hide.",
    )
    trust_3_body  = models.CharField(
        max_length=180, blank=True, default="",
        help_text="Bullet 3 — supporting line.",
    )
    trust_4_title = models.CharField(
        max_length=80, blank=True, default="",
        help_text="Bullet 4 — bold title. Blank = hide.",
    )
    trust_4_body  = models.CharField(
        max_length=180, blank=True, default="",
        help_text="Bullet 4 — supporting line.",
    )
    # ── SECTION PHOTOS ────────────────────────────────────────────────────────
    photo_farmers        = models.ImageField(
        upload_to="about/sections/", blank=True, null=True,
        help_text="Section 1 card — 'Directly From Farmers' photo.",
    )
    photo_farms          = models.ImageField(
        upload_to="about/sections/", blank=True, null=True,
        help_text="Section 1 card — 'Nepal's Best Farms' photo.",
    )
    photo_quality_check  = models.ImageField(
        upload_to="about/sections/", blank=True, null=True,
        help_text="Section 1 card — 'Quality Checked' photo.",
    )
    photo_logistics      = models.ImageField(
        upload_to="about/sections/", blank=True, null=True,
        help_text="Section 2 — 'Delivery Speed & Freshness' photo (left side).",
    )
    photo_quality        = models.ImageField(
        upload_to="about/sections/", blank=True, null=True,
        help_text="Section 3 — 'Fresher Than the Market' photo (right side).",
    )
    photo_trust          = models.ImageField(
        upload_to="about/sections/", blank=True, null=True,
        help_text="Section 4 — 'Your Trust, Our Promise' photo (left side).",
    )

    class Meta:
        verbose_name        = "About Page"
        verbose_name_plural = "About Page"

    def __str__(self):
        return "About Page Content"

    @property
    def trust_bullets(self):
        """Yield only the trust bullets whose title is filled in. Template
        loops this — blank slots hide themselves automatically."""
        out = []
        for i in (1, 2, 3, 4):
            title = (getattr(self, f"trust_{i}_title") or "").strip()
            body  = (getattr(self, f"trust_{i}_body")  or "").strip()
            if title:
                out.append({"title": title, "body": body})
        return out

    def save(self, *args, **kwargs):
        self.pk = 1
        # Hero fills 100vh — needs full resolution
        result = _optimize_image(self.hero_image, max_size=(1920, 1080), quality=88, force_jpeg=True)
        if result:
            content, new_name = result
            self.hero_image.save(new_name, content, save=False)
        # Section photos are smaller UI cards — lower res is fine
        for field in ("photo_farmers", "photo_farms", "photo_quality_check",
                      "photo_logistics", "photo_quality", "photo_trust"):
            img = getattr(self, field)
            result = _optimize_image(img, max_size=(1200, 900), quality=85, force_jpeg=True)
            if result:
                content, new_name = result
                img.save(new_name, content, save=False)
        super().save(*args, **kwargs)
        cache.delete(HOME_CACHE_KEY)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class AboutImage(models.Model):
    """Images shown in the visual block on the About page."""
    about   = models.ForeignKey(AboutPage, on_delete=models.CASCADE, related_name="images")
    image   = models.ImageField(upload_to="about/", help_text="Staff, branch, or fruit photo.")
    caption = models.CharField(max_length=120, blank=True,
                                help_text="Optional caption shown below the image.")
    order   = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering            = ["order"]
        verbose_name        = "About Page Image"
        verbose_name_plural = "About Page Images"

    def __str__(self):
        return self.caption or f"About Image #{self.pk}"

    def save(self, *args, **kwargs):
        original_name = self.image.name if self.image else None
        result = _optimize_image(self.image, max_size=(1200, 900), quality=85, force_jpeg=True)
        if result:
            content, new_name = result
            self.image.save(new_name, content, save=False)
            if original_name and original_name != self.image.name:
                self.image.storage.delete(original_name)
        super().save(*args, **kwargs)


# ── DELIVERY INFO ─────────────────────────────────────────────────────────────

class DeliveryInfo(models.Model):
    """Singleton — Delivery areas, timing, charges, and special instructions."""
    cta_title = models.CharField(max_length=80, blank=True, default="Ready to order fresh fruits?",
                                 help_text="Heading of the 'ready to order' box at the bottom of the page.")
    cta_text  = models.CharField(max_length=160, blank=True,
                                 default="Same-day delivery across Kathmandu, checked before it reaches you.",
                                 help_text="Line under that heading.")
    intro_text      = models.TextField(
        blank=True,
        default="Fresh fruit doesn't like to wait — and neither should you. Order in a few "
                "taps and we hand-pick your basket the same morning, then carry it to your "
                "door across the valley. Here's everything about how we deliver, along with "
                "answers to the questions we hear most.",
        help_text="Warm intro paragraph shown at the very top of the Delivery & FAQ page. "
                  "Leave blank to hide it.",
    )
    same_day_note   = models.CharField(
        max_length=120, default="Order before 2:00 PM",
        help_text="Small note under the 'Same Day Delivery' card.",
    )
    next_day_note   = models.CharField(
        max_length=120, default="Orders placed after 2:00 PM",
        help_text="Small note under the 'Next Day Delivery' card.",
    )
    windows_intro   = models.CharField(
        max_length=200, blank=True,
        default="Two delivery windows. Pick whichever suits you.",
        help_text="One line under the 'Pick your delivery window' heading. Do NOT "
                  "repeat the cut-off times here — the two cards below already show "
                  "them, and duplicating times means they go stale. Blank to hide.",
    )
    same_day_detail = models.CharField(
        max_length=120, blank=True, default="Delivered by evening",
        help_text="One-line promise under the Same Day card, e.g. 'Delivered by "
                  "evening'. Leave blank to hide that line.",
    )
    next_day_detail = models.CharField(
        max_length=120, blank=True, default="Delivered tomorrow morning",
        help_text="One-line promise under the Next Day card, e.g. 'Delivered "
                  "tomorrow morning'. Leave blank to hide that line.",
    )
    areas_covered   = models.TextField(
        default="Kathmandu\nLalitpur\nBhaktapur",
        help_text="Delivery coverage areas — one per line.",
    )
    map_embed       = models.TextField(
        blank=True, default="",
        # help_text is rendered as raw HTML in the admin — keep tags escaped, or
        # the browser builds a real unclosed <iframe> that eats the Save button.
        help_text="Optional: paste an &lt;iframe&gt; embed code from Google Maps. Leave blank to hide.",
    )
    show_delivery_charge = models.BooleanField(
        default=False,
        help_text="Tick to show the delivery charge on the Delivery & FAQ page. "
                  "Leave OFF if the charge depends on the customer's location — "
                  "a single site-wide number would be wrong for most of them, and "
                  "quoting the wrong price is worse than quoting none.",
    )
    delivery_charge = models.PositiveIntegerField(
        default=0,
        help_text="Fixed delivery charge in Rs. Set to 0 to display 'Free'. Only "
                  "shown when 'Show delivery charge' above is ticked.",
    )
    notes           = models.TextField(
        blank=True, default="",
        help_text="Extra delivery notes — COD rules, minimum order, special instructions, etc.",
    )

    class Meta:
        verbose_name        = "Delivery Information"
        verbose_name_plural = "Delivery Information"

    def __str__(self):
        return "Delivery Info"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


# ── CONTACT / BRANCHES PAGE ────────────────────────────────────────────────────

class ContactPage(models.Model):
    """Singleton — editable content for the Branches / Contact page."""
    bridge_title = models.CharField(max_length=80, blank=True, default="We'll bring it to your door",
                                    help_text="Big line in the 'to your door' band.")
    bridge_sub   = models.CharField(max_length=200, blank=True,
                                    default="Same-day across Kathmandu — your fruit packed fresh the day it's delivered.",
                                    help_text="Line under it.")
    intro_text = models.TextField(
        blank=True,
        default="Our shops open early, when the crates are freshly unloaded and the day's "
                "best fruit is still cool from the morning. Walk in, take your time, and let "
                "our team help you pick the ripest of the lot — the same fruit we'd carry "
                "home ourselves.",
        help_text="Warm intro paragraph shown near the top of the Branches page. "
                  "Leave blank to hide it.",
    )

    class Meta:
        verbose_name        = "Branches Page"
        verbose_name_plural = "Branches Page"

    def __str__(self):
        return "Branches Page"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


# ── FAQ ───────────────────────────────────────────────────────────────────────

class FAQItem(models.Model):
    """Frequently Asked Questions — displayed as an accordion on the Info page."""
    question  = models.CharField(max_length=200)
    answer    = models.TextField()
    order     = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering            = ["order"]
        verbose_name        = "FAQ Item"
        verbose_name_plural = "FAQ Items"

    def __str__(self):
        return self.question


# ── POLICY PAGE ───────────────────────────────────────────────────────────────

class PolicyPage(models.Model):
    """Singleton — Legal and operational policies shown on the Info page."""
    terms_conditions = models.TextField(
        default="By placing an order with Falfruit, you agree to our delivery schedule and product availability. Orders are subject to change based on seasonal supply.",
        help_text="Terms and Conditions text.",
    )
    refund_policy    = models.TextField(
        default="Damaged or incorrect items can be returned on the same day of delivery for a replacement or full refund. Contact us via WhatsApp immediately upon receipt.",
        help_text="Refund and return policy.",
    )
    privacy_policy   = models.TextField(
        default="We collect your name and phone number only for the purpose of processing and delivering your order. Your personal data is never shared with third parties.",
        help_text="Privacy policy.",
    )
    payment_policy   = models.TextField(
        default="We currently accept Cash on Delivery (COD) only. Payment is collected by our delivery staff upon successful delivery.",
        help_text="Payment policy.",
    )

    class Meta:
        verbose_name        = "Policies Page"
        verbose_name_plural = "Policies Page"

    def __str__(self):
        return "Policies"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


# ── VACANCY PAGE ──────────────────────────────────────────────────────────────

class VacancyPage(models.Model):
    """Singleton — controls the /vacancy/ page intro and hiring status."""
    intro_text = models.TextField(
        default="We're always looking for passionate people to join our team.",
        help_text="Short paragraph shown at the top of the vacancies page.",
    )
    is_hiring  = models.BooleanField(
        default=False,
        help_text="Switch ON to show open positions. Switch OFF to show 'No open positions' message.",
    )

    class Meta:
        verbose_name        = "Vacancy Page"
        verbose_name_plural = "Vacancy Page"

    def __str__(self):
        return "Vacancy Page"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class VacancyListing(models.Model):
    """Individual job opening shown on the /vacancy/ page."""
    TYPE_CHOICES = [
        ("full_time", "Full Time"),
        ("part_time", "Part Time"),
        ("contract",  "Contract"),
    ]
    # Purely structural: lets the admin edit roles INSIDE the Vacancy Page
    # screen instead of a second, disconnected sidebar entry. Nullable so no
    # existing row can break; the view still queries listings directly.
    page         = models.ForeignKey(
        "VacancyPage", on_delete=models.CASCADE, related_name="listings",
        null=True, blank=True, default=1,
    )
    title        = models.CharField(max_length=100,
                                    help_text="e.g. Delivery Rider, Packing Staff")
    job_type     = models.CharField(max_length=20, choices=TYPE_CHOICES, default="full_time")
    location     = models.CharField(max_length=100, default="Kathmandu")
    description  = models.TextField(help_text="What the role involves.")
    how_to_apply = models.TextField(
        help_text="e.g. Call us or WhatsApp your name and role to 9XXXXXXXXX",
    )
    is_active    = models.BooleanField(default=True,
                                       help_text="Uncheck to hide this role without deleting it.")
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Vacancy"
        verbose_name_plural = "Vacancies"
        ordering            = ["-created_at"]

    def __str__(self):
        return f"{self.title} ({self.get_job_type_display()})"


class PromoCode(models.Model):
    DISCOUNT_TYPE_CHOICES = [
        ("percent", "Percentage Off"),
        ("fixed",   "Fixed Rs. Off"),
    ]
    code           = models.CharField(max_length=30, unique=True,
                                       help_text="e.g. FRESH20 — stored uppercase, case-insensitive lookup")
    discount_type  = models.CharField(max_length=10, choices=DISCOUNT_TYPE_CHOICES, default="percent")
    discount_value = models.DecimalField(max_digits=8, decimal_places=2,
                                          help_text="Percentage (0-100) or fixed Rs. amount")
    min_order_amount = models.PositiveIntegerField(
        default=0,
        help_text="Minimum cart total in Rs. before this code can be applied. 0 = no minimum.",
    )
    max_uses       = models.PositiveIntegerField(
        default=0,
        help_text="Maximum total uses across all customers. 0 = unlimited.",
    )
    uses_count     = models.PositiveIntegerField(default=0, editable=False,
                                                  help_text="Auto-incremented on each valid redemption.")
    valid_from     = models.DateField(null=True, blank=True)
    valid_until    = models.DateField(null=True, blank=True)
    is_active      = models.BooleanField(default=True)
    created_at     = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Promo Code"
        verbose_name_plural = "Promo Codes"
        ordering            = ["-created_at"]

    def __str__(self):
        sym = "%" if self.discount_type == "percent" else " Rs."
        return f"{self.code} — {self.discount_value}{sym} off"

    def save(self, *args, **kwargs):
        self.code = self.code.upper().strip()
        super().save(*args, **kwargs)


# ── BLOG / RECIPES ────────────────────────────────────────────────────────────

class BlogPost(models.Model):
    title        = models.CharField(max_length=200)
    slug         = models.SlugField(max_length=220, unique=True, blank=True, default="")
    excerpt      = models.TextField(
        blank=True, default="",
        help_text="Short teaser shown on the listing page (1-2 sentences).",
    )
    body         = models.TextField(
        help_text="Full post content. Plain text with paragraph breaks.",
    )
    cover_image  = models.ImageField(
        upload_to="blog/", blank=True, null=True,
        help_text="Featured image shown on the listing card and at top of post.",
    )
    published_at = models.DateField(null=True, blank=True,
                                    help_text="Leave blank for draft.")
    is_published = models.BooleanField(default=False)
    tagged_products = models.ManyToManyField(
        Product, blank=True, related_name="blog_posts",
        help_text="Products featured in this post — shown as 'Shop these products' at the bottom.",
    )
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Blog Post"
        verbose_name_plural = "Blog Posts"
        ordering            = ["-published_at", "-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            from django.utils.text import slugify
            base = slugify(self.title) or f"post-{self.pk or 'new'}"
            slug = base
            n = 1
            while BlogPost.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        result = _optimize_image(self.cover_image, max_size=(1200, 800), quality=85, force_jpeg=True)
        if result:
            content, new_name = result
            self.cover_image.save(new_name, content, save=False)
        super().save(*args, **kwargs)


# ── CONTACT MESSAGES ──────────────────────────────────────────────────────────

class ContactMessage(models.Model):
    STATUS_CHOICES = [
        ("new",     "New"),
        ("read",    "Read"),
        ("replied", "Replied"),
    ]
    name       = models.CharField(max_length=100)
    email      = models.EmailField(blank=True, default="")
    phone      = models.CharField(max_length=20, blank=True, default="")
    subject    = models.CharField(max_length=200)
    message    = models.TextField()
    status     = models.CharField(max_length=10, choices=STATUS_CHOICES, default="new")
    created_at = models.DateTimeField(auto_now_add=True)
    admin_note = models.TextField(blank=True, default="",
                                   help_text="Internal reply notes.")

    class Meta:
        verbose_name        = "Contact Message"
        verbose_name_plural = "Contact Messages"
        ordering            = ["-created_at"]

    def __str__(self):
        return f"{self.name} — {self.subject[:50]}"


# ── SMS SETTINGS + OTP ────────────────────────────────────────────────────────

class SmsSettings(models.Model):
    """
    Singleton — SMS gateway configuration for OTP delivery.

    Ships with a "Log only" provider so the whole forgot-password flow can be
    exercised end-to-end without a real SMS credit: the OTP is written to the
    ErrorLog table (level=INFO) instead of sent. Swap to Sparrow/Generic and
    fill in the token when the real API is ready.
    """
    PROVIDER_CHOICES = [
        ("log_only", "Log only (no token yet / dry run)"),
        ("sparrow",  "Sparrow SMS (Nepal)"),
        ("generic",  "Generic HTTP gateway"),
    ]
    METHOD_CHOICES = [("GET", "GET"), ("POST", "POST")]

    enabled       = models.BooleanField(default=True,
        help_text="Master switch — turn off to fall back to email-only OTP.")
    provider      = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default="log_only")

    api_url       = models.URLField(blank=True, default="",
        help_text="Gateway endpoint URL. Sparrow default: https://api.sparrowsms.com/v2/sms/")
    api_token     = models.CharField(max_length=200, blank=True, default="",
        help_text="Paste the provider API token here. Empty = won't send.")
    sender_id     = models.CharField(max_length=32, blank=True, default="Demo",
        help_text='Approved sender / "from" identity.')

    http_method   = models.CharField(max_length=4, choices=METHOD_CHOICES, default="POST")
    token_param   = models.CharField(max_length=32, default="token")
    sender_param  = models.CharField(max_length=32, default="from")
    to_param      = models.CharField(max_length=32, default="to")
    message_param = models.CharField(max_length=32, default="text")
    extra_params  = models.TextField(blank=True, default="",
        help_text="Optional extra gateway parameters, one per line: key=value")

    message_template = models.CharField(
        max_length=160,
        default="Your Falfruit code is {code}. Valid for 10 minutes.",
        help_text="Use {code} where the OTP should appear.",
    )
    daily_send_limit = models.PositiveIntegerField(default=200,
        help_text="Safety cap on messages sent per rolling 24h across all users.")

    class Meta:
        verbose_name        = "SMS Settings"
        verbose_name_plural = "SMS Settings"

    def __str__(self):
        return "SMS Settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Otp(models.Model):
    """One-time password for the forgot-password flow (SMS or email)."""
    CHANNEL_CHOICES = [("sms", "SMS"), ("email", "Email")]

    user       = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="otps")
    channel    = models.CharField(max_length=5, choices=CHANNEL_CHOICES)
    # Where we sent it (masked in UI; useful in support tickets)
    destination = models.CharField(max_length=254)
    code       = models.CharField(max_length=8)
    attempts   = models.PositiveSmallIntegerField(default=0)
    used       = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        ordering            = ["-created_at"]
        verbose_name        = "One-Time Password"
        verbose_name_plural = "One-Time Passwords"

    def __str__(self):
        return f"OTP for {self.user_id} via {self.channel} ({'used' if self.used else 'pending'})"

    @property
    def is_expired(self):
        from django.utils import timezone
        return timezone.now() >= self.expires_at


# ── ERROR LOG ─────────────────────────────────────────────────────────────────

class ErrorLog(models.Model):
    """
    One row per unique error (dedup by fingerprint). A recurring error bumps
    `count` and `last_seen` instead of piling up new rows, so the admin list
    stays readable.

    Populated by two channels:
      * core.error_capture.DBErrorHandler — any Python ERROR log record
        (Django 500s, view exceptions, background-thread failures)
      * /api/error-report/ — window.onerror / unhandledrejection posted from
        the visitor's browser
    """
    LEVEL_CHOICES = [
        ("ERROR",   "Error"),
        ("WARNING", "Warning"),
        ("INFO",    "Info"),
    ]
    SOURCE_CHOICES = [
        ("server", "Server (Python)"),
        ("client", "Client (browser JS)"),
    ]

    level        = models.CharField(max_length=10, choices=LEVEL_CHOICES, default="ERROR", db_index=True)
    source       = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="server", db_index=True)
    fingerprint  = models.CharField(max_length=32, unique=True, db_index=True)
    message      = models.TextField(help_text="Short summary — the first line of the exception or JS error.")
    traceback    = models.TextField(blank=True, default="",
                                    help_text="Full Python traceback or JS stack, if any.")
    url          = models.URLField(max_length=500, blank=True, default="",
                                    help_text="Where the error was triggered (request URL or page URL).")
    user_agent   = models.CharField(max_length=400, blank=True, default="")
    ip_address   = models.GenericIPAddressField(null=True, blank=True)
    user         = models.ForeignKey("auth.User", on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name="triggered_errors")
    count        = models.PositiveIntegerField(default=1,
                                                help_text="How many times this exact error has been seen.")
    first_seen   = models.DateTimeField(auto_now_add=True)
    last_seen    = models.DateTimeField(auto_now_add=True, db_index=True)
    notified_at  = models.DateTimeField(null=True, blank=True,
                                        help_text="Last time an email was sent for this fingerprint.")
    resolved     = models.BooleanField(default=False, db_index=True,
                                       help_text="Tick when a fix is deployed — hides this from the default list.")

    class Meta:
        ordering            = ["-last_seen"]
        verbose_name        = "Error Log"
        verbose_name_plural = "Error Logs"

    def __str__(self):
        return f"[{self.level}] {self.message[:80]}"


# ── CACHE INVALIDATION ────────────────────────────────────────────────────────
class DiscountCampaign(models.Model):
    """
    A time-boxed % discount for an occasion (Father's Day, Janai Purnima, ...).

    Attach whole CATEGORIES and/or specific PRODUCTS. A product's discount is the
    highest ACTIVE campaign that covers it. The discounted price is CHARGED, not
    just shown — all the price math lives in core/discounts.py and flows through
    the server-side order recompute, so the cart total and the real order both
    use the sale price.
    """
    name        = models.CharField(max_length=80,
                    help_text="Occasion name, e.g. \"Father's Day Sale\".")
    percent     = models.PositiveSmallIntegerField(
                    validators=[MinValueValidator(1), MaxValueValidator(90)],
                    help_text="Percent off, 1–90.")
    is_active   = models.BooleanField(default=False,
                    help_text="Master on/off switch for this sale.")
    starts_at   = models.DateTimeField(null=True, blank=True,
                    help_text="Optional auto-start. Leave blank to control purely with the switch above.")
    ends_at     = models.DateTimeField(null=True, blank=True,
                    help_text="Optional auto-end. Leave blank to control purely with the switch above.")
    categories  = models.ManyToManyField("Category", blank=True, related_name="discount_campaigns",
                    help_text="Every product in these categories gets the discount.")
    products    = models.ManyToManyField("Product", blank=True, related_name="discount_campaigns",
                    help_text="Specific products to discount, on top of the categories above.")
    badge_label = models.CharField(max_length=24, blank=True, default="",
                    help_text="Badge shown on discounted cards. Blank = \"X% OFF\".")
    badge_color = models.CharField(max_length=9, blank=True, default="#d02b2b",
                    help_text="Badge & banner BACKGROUND colour (hex).")
    text_color  = models.CharField(max_length=9, blank=True, default="#ffffff",
                    help_text="Badge & banner TEXT colour (hex).")
    show_banner = models.BooleanField(default=True,
                    help_text="Show a site-wide announcement bar while this sale is live.")
    banner_text = models.CharField(max_length=140, blank=True, default="",
                    help_text="Banner text. Blank = a sensible default built from the name + percent.")
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering            = ["-is_active", "-created_at"]
        verbose_name        = "Discount / Sale"
        verbose_name_plural = "Discounts / Sales"

    def __str__(self):
        state = " • LIVE" if self.is_live() else (" • on" if self.is_active else "")
        return f"{self.name} (−{self.percent}%){state}"

    def is_live(self, now=None):
        """Active switch on AND (if set) inside the start/end window."""
        if not self.is_active:
            return False
        from django.utils import timezone
        now = now or timezone.now()
        if self.starts_at and now < self.starts_at:
            return False
        if self.ends_at and now > self.ends_at:
            return False
        return True

    @property
    def banner_message(self):
        if self.banner_text.strip():
            return self.banner_text.strip()
        return f"🎉 {self.name} — {self.percent}% OFF"


# Bust the home view cache instantly when categories or products change in admin.
# Without this, order/name/availability changes take up to 5 minutes to appear.

def _bust_home_cache(sender=None, instance=None, **kwargs):
    # Bust the shared context caches AND the per-view page caches so any admin
    # edit shows up on the next page load instead of waiting out the 10-min TTL.
    keys = [
        HOME_CACHE_KEY, SITE_CTX_CACHE_KEY, SITE_SETTINGS_CACHE_KEY,
        "view_info", "view_about", "view_contact", "view_vacancy",
    ]
    # Product/category detail pages are cached per-slug — bust the edited one.
    if isinstance(instance, Product):
        if instance.slug:
            keys.append(f"view_product_{instance.slug}")
        if instance.category_id:
            cat_slug = (
                Category.objects.filter(pk=instance.category_id)
                .values_list("slug", flat=True).first()
            )
            if cat_slug:
                keys.append(f"view_category_{cat_slug}")
    elif isinstance(instance, Category) and instance.slug:
        keys.append(f"view_category_{instance.slug}")
    cache.delete_many(keys)

for _model in (Category, Product, SiteSettings, PricingExtra,
               HeroVideo, HeroPhoto, Branch, BranchDetail,
               FooterLink, Testimonial, HowStep,
               AboutPage, AboutImage, DeliveryInfo, ContactPage, FAQItem, PolicyPage,
               VacancyPage, VacancyListing, DeliveryZone, BlogPost,
               DiscountCampaign):
    post_save.connect(_bust_home_cache, sender=_model)
    post_delete.connect(_bust_home_cache, sender=_model)

# Toggling a campaign's category/product lists is an m2m change, not a save —
# bust the caches for those too so a sale reflects on the next page load.
from django.db.models.signals import m2m_changed  # noqa: E402

def _bust_on_m2m(sender, instance, action, **kwargs):
    if action in ("post_add", "post_remove", "post_clear"):
        _bust_home_cache(instance=instance)

m2m_changed.connect(_bust_on_m2m, sender=DiscountCampaign.categories.through)
m2m_changed.connect(_bust_on_m2m, sender=DiscountCampaign.products.through)


def _recipe_changed(sender, instance, **kwargs):
    """
    When a RecipeIngredient or PriceAdjustment is saved/deleted, recalculate
    the parent product's price (if auto_price is on) and bust the page cache.
    Uses .update() to avoid re-triggering Product.save() signals.
    """
    product = instance.product
    if product.auto_price:
        try:
            Product.objects.filter(pk=product.pk).update(
                price=product.calculate_recipe_price()
            )
        except Exception:
            logger.exception("_recipe_changed: price recalc failed for product pk=%s", product.pk)
    cache.delete(HOME_CACHE_KEY)
    cache.delete(SITE_CTX_CACHE_KEY)

for _model in (RecipeIngredient, PriceAdjustment):
    post_save.connect(_recipe_changed, sender=_model)
    post_delete.connect(_recipe_changed, sender=_model)
