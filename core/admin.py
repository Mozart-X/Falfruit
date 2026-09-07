"""
core/admin.py
Professional admin panel — clean sections, no duplicates, logical partitions.
"""
from django.contrib import admin
from django.contrib.admin import AdminSite
from django.contrib.auth.models import User, Group
from django.contrib.auth.admin import UserAdmin, GroupAdmin
from django.contrib.auth.forms import UserChangeForm
from django import forms
from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.text import Truncator
from django.utils import timezone
from .models import (
    SiteSettings, Category, Product, ProductBadge,
    HowStep, Testimonial, FooterLink,
    Branch, BranchDetail, Order, OrderItem, ErrorLog, HeroVideo, HeroPhoto, FeedbackSubmission,
    SmsSettings, Otp,
    PricingExtra, RecipeIngredient, PriceAdjustment,
    AboutPage, AboutImage, DeliveryInfo, ContactPage, FAQItem, PolicyPage,
    UserProfile, DeliveryZone,
    VacancyPage, VacancyListing,
    PromoCode, ContactMessage,
    DiscountCampaign,
)

# ══════════════════════════════════════════════════════════════════════════════
# CUSTOM ADMIN SITE  — reorganised index into 4 logical groups
# ══════════════════════════════════════════════════════════════════════════════

_GROUPS = [
    ("STORE",     ["Product", "ProductBadge", "Category", "PricingExtra", "Order", "PromoCode", "DiscountCampaign"]),
    ("CONTENT",   ["SiteSettings", "HeroPhoto", "HeroVideo", "HowStep", "Testimonial",
                   "AboutPage", "DeliveryInfo", "ContactPage", "FAQItem", "PolicyPage"]),
    ("LOCATIONS", ["Branch"]),
    ("ENGAGE",    ["FooterLink", "FeedbackSubmission",
                   "SmsSettings", "Otp", "VacancyPage",
                   "ContactMessage", "ErrorLog", "LogEntry"]),
    ("USERS",     ["User", "Group", "UserProfile"]),
]


class FalfruitAdminSite(AdminSite):
    site_header = "Falfruit Management"
    site_title  = "Falfruit"
    index_title = "Dashboard"

    def each_context(self, request):
        # Expose whether the CURRENT viewer is a protected "god" owner, so the
        # header can turn red as a danger/internal signal. Purely cosmetic and
        # fail-safe: any error just means no red banner.
        ctx = super().each_context(request)
        try:
            ctx["is_god"] = _is_protected(getattr(request, "user", None))
        except Exception:
            ctx["is_god"] = False
        return ctx

    def get_app_list(self, request, app_label=None):
        # Flatten Django's real model registry into a dict keyed by object_name.
        # super() has already checked permissions — only models the user can see
        # appear here.
        model_dict = {}
        for app in super().get_app_list(request):
            for model in app["models"]:
                model_dict[model["object_name"]] = model

        result = []
        for group_name, names in _GROUPS:
            models = [model_dict[n] for n in names if n in model_dict]
            if models:
                result.append({
                    "name":             group_name,
                    "app_label":        group_name.lower(),
                    "app_url":          "",
                    "has_module_perms": True,
                    "models":           models,
                })
        return result


falfruit_admin = FalfruitAdminSite(name="admin")


# ══════════════════════════════════════════════════════════════════════════════
# 1. SITE SETTINGS  (singleton — one row only)
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(SiteSettings, site=falfruit_admin)
class SiteSettingsAdmin(admin.ModelAdmin):
    fieldsets = (

        # ── Warning ───────────────────────────────────────────────────────────
        ("", {
            "fields": ("site_warning",),
        }),

        # ── Brand ─────────────────────────────────────────────────────────────
        ("Brand Identity", {
            "description": "Your company name, logo, and favicon shown across the whole site.",
            "fields": (
                "company_name", "company_tagline",
                ("logo", "logo_preview"),
                ("logo_alt_text", "show_logo_image", "show_logo_text"),
                "favicon",
            ),
        }),

        # ── Hero Text ─────────────────────────────────────────────────────────
        ("Hero — Text, Buttons & Fallback Image", {
            "description": (
                "Controls the text overlay on the hero section and the fallback background image. "
                "Upload additional background images/videos via Hero Photos and Hero Videos below."
            ),
            "fields": (
                "hero_badge_text",
                "hero_headline",
                "hero_headline_em",
                "hero_description",
                ("hero_cta_primary", "hero_cta_secondary"),
                "hero_video_enabled",
                "hero_image",
            ),
        }),

        # ── Login Page ───────────────────────────────────────────────────────
        ("Login Page Background", {
            "description": "Optional background photo shown behind the login/register card.",
            "fields": ("login_bg",),
        }),

        # ── Hero Stats (collapsed) ────────────────────────────────────────────
        ("Hero Stats", {
            "classes": ("collapse",),
            "description": "Three numbers shown at the bottom of the hero section. Leave any label blank to hide that stat.",
            "fields": (
                ("stat_1_num", "stat_1_label"),
                ("stat_2_num", "stat_2_label"),
                ("stat_3_num", "stat_3_label"),
            ),
        }),

        # ── Marquee (collapsed) ───────────────────────────────────────────────
        ("Scrolling Marquee Strip", {
            "classes": ("collapse",),
            "description": "Scrolling text bar below the hero. Separate items with ' · '",
            "fields": ("marquee_text",),
        }),

        # ── Contact & Social ──────────────────────────────────────────────────
        ("Contact & Social Links", {
            "description": "Used in the footer, WhatsApp widget, and Find Us section.",
            "fields": (
                "whatsapp_number",
                "phone_display",
                "email",
                "address",
                "facebook_url",
                "instagram_url",
                "tiktok_url",
            ),
        }),

        # ── Footer (collapsed) ────────────────────────────────────────────────
        ("⚠️ Footer Details — Dev only, do not touch", {
            "classes": ("collapse",),
            "description": "Footer logo, tagline, copyright line, and small footnote shown in the site footer.",
            "fields": (
                ("footer_logo", "footer_logo_preview"),
                "show_footer_logo_text",
                "footer_tagline", "copyright_text", "footer_note",
            ),
        }),

        # ── SEO (collapsed) ───────────────────────────────────────────────────
        ("⚠️ SEO — Dev only, do not touch", {
            "classes": ("collapse",),
            "description": "Page title, meta description, and keywords for search engines.",
            "fields": ("meta_title", "meta_description", "meta_keywords"),
        }),

        # ── Analytics (collapsed) ─────────────────────────────────────────────
        ("⚠️ Analytics — Dev only, do not touch", {
            "classes": ("collapse",),
            "description": "Google Analytics 4 Measurement ID. Leave blank to disable tracking.",
            "fields": ("ga4_measurement_id",),
        }),

        # ── Order Notifications ───────────────────────────────────────────────
        ("Order Notification Settings", {
            "description": "Configure email notifications for new orders. "
                           "The Gmail Address and App Password below are also used "
                           "by developer error notifications.",
            "fields": ("enable_order_notifications", "notification_emails", "smtp_email", "smtp_password"),
        }),
        # ── Error Notifications ───────────────────────────────────────────────
        ("Error Notifications (Developer)", {
            "description": "When enabled, the site emails these developer address(es) "
                           "whenever the site crashes or a visitor's browser reports a JavaScript error. "
                           "All errors are also stored under ENGAGE → Error Logs.",
            "fields": ("enable_error_notifications", "error_notification_emails"),
        }),
    )

    readonly_fields = ("logo_preview", "footer_logo_preview", "site_warning")

    def site_warning(self, obj):
        # Static trusted HTML with no interpolation — mark_safe is the right
        # call here. format_html() with no args raises TypeError on Django 5+.
        return mark_safe(
            '<div style="'
            'background:#b71c1c;color:#fff;padding:10px 18px;border-radius:5px;'
            'border-left:6px solid #7f0000;font-size:0.82rem;line-height:1.6;'
            'box-shadow:0 2px 6px rgba(0,0,0,0.35);display:flex;align-items:flex-start;gap:12px;'
            'margin-left:-13em;width:calc(100% + 13em);box-sizing:border-box;overflow:hidden;">'
            '<span style="font-size:1.57rem;flex-shrink:0;margin-top:1px;">⚠️</span>'
            '<span style="min-width:0;word-wrap:break-word;">'
            '<strong style="font-size:0.88rem;letter-spacing:0.02em;">'
            'WARNING — You are editing LIVE production data.</strong> '
            'Any change you save takes effect on the website <strong>instantly</strong>. '
            'A single wrong edit can break the homepage, wipe contact details, or take down the entire site. '
            '<strong>DO NOT TOUCH ANYTHING UNLESS YOU KNOW EXACTLY WHAT YOU ARE DOING.</strong>'
            '<br>If in doubt — close this page and call the developer.'
            '</span>'
            '</div>'
        )
    site_warning.short_description = ""

    def changelist_view(self, request, extra_context=None):
        obj = SiteSettings.load()
        return HttpResponseRedirect(
            reverse("admin:core_sitesettings_change", args=[obj.pk])
        )

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()


    def has_delete_permission(self, request, obj=None):
        return False

    def logo_preview(self, obj):
        if obj.logo:
            return format_html('<img src="{}" style="height:48px; border-radius:4px;"/>', obj.logo.url)
        return "—"
    logo_preview.short_description = "Preview"

    def footer_logo_preview(self, obj):
        if obj.footer_logo:
            return format_html('<img src="{}" style="height:48px; border-radius:4px; background:#0b4d2e; padding:4px;"/>', obj.footer_logo.url)
        return "—"
    footer_logo_preview.short_description = "Footer Logo Preview"


# ══════════════════════════════════════════════════════════════════════════════
# 2. HERO BACKGROUND MEDIA
#    ONE place for hero images (Hero Photos) and ONE for hero videos (Hero Videos).
#    No duplicate image upload anywhere else.
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(HeroPhoto, site=falfruit_admin)
class HeroPhotoAdmin(admin.ModelAdmin):
    """
    Hero background photos — shown when no video is playing.
    The first active photo (lowest order) is also used as the page CSS background fallback.
    """
    list_display  = ("photo_preview", "label", "device", "is_active", "order")
    list_editable = ("label", "device", "is_active", "order")
    ordering      = ("order",)

    def photo_preview(self, obj):
        if obj.photo:
            return format_html(
                '<img src="{}" width="140" height="80" style="border-radius:6px; object-fit:cover;"/>',
                obj.photo.url
            )
        return "—"
    photo_preview.short_description = "Preview"


@admin.register(HeroVideo, site=falfruit_admin)
class HeroVideoAdmin(admin.ModelAdmin):
    """
    Hero background videos — played when hero_video_enabled is ON.
    If no video exists or video is off, Hero Photos are shown instead.
    """
    list_display  = ("video_preview", "label", "device", "playback_speed",
                     "hold_last_frame", "is_active", "order")
    # Speed and hold are edited straight from the list: they are settings you
    # tune by watching the result and nudging, not once-at-upload decisions.
    list_editable = ("label", "device", "playback_speed", "hold_last_frame",
                     "is_active", "order")
    ordering      = ("order",)

    def video_preview(self, obj):
        if obj.video:
            return format_html(
                '<video src="{}" width="140" height="80" style="border-radius:6px; object-fit:cover;" muted></video>',
                obj.video.url
            )
        return "—"
    video_preview.short_description = "Preview"


# ══════════════════════════════════════════════════════════════════════════════
# 3. STORE — Products & Categories
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(Category, site=falfruit_admin)
class CategoryAdmin(admin.ModelAdmin):
    list_display        = ("cover_preview", "name", "slug", "category_type", "is_organic", "order")
    list_editable       = ("order",)
    prepopulated_fields = {"slug": ("name",)}
    search_fields       = ("name", "slug")
    ordering            = ("order",)
    readonly_fields     = ("cover_preview", "hero_preview")

    fieldsets = (
        (None, {
            "fields": ("name", "slug", "order"),
        }),
        ("Story & Details", {
            "description": "What makes this category special? Fill these once — every product inside inherits this context.",
            "fields": ("description", "story", "best_for", "nutrition_note"),
        }),
        ("Tags", {
            "fields": (("category_type", "is_organic"),),
        }),
        ("Card pill", {
            "description": "The little tag shown above a product's name on its card. "
                           "Pick an emoji and a hex colour; text colour is auto-chosen.",
            "fields": (("icon", "pill_color"),),
        }),
        ("Images", {
            "description": "Cover image shown on category cards. Hero image shown as full-width banner.",
            "fields": (
                ("cover_image", "cover_preview"),
                ("hero_image",  "hero_preview"),
            ),
        }),
        ("SEO", {
            "classes": ("collapse",),
            "description": "Leave blank to auto-generate from category name and description.",
            "fields": ("meta_title", "meta_description"),
        }),
    )

    def cover_preview(self, obj):
        if obj.cover_image:
            return format_html(
                '<img src="{}" style="height:40px;border-radius:6px;object-fit:cover;"/>',
                obj.cover_image.url,
            )
        return "—"
    cover_preview.short_description = "Cover"

    def hero_preview(self, obj):
        if obj.hero_image:
            return format_html(
                '<img src="{}" style="height:60px;width:160px;border-radius:6px;object-fit:cover;"/>',
                obj.hero_image.url,
            )
        return "—"
    hero_preview.short_description = "Hero Preview"


class RecipeIngredientInline(admin.TabularInline):
    model               = RecipeIngredient
    fk_name             = "product"
    extra               = 1
    classes             = ("collapse",)
    verbose_name        = "Ingredient Line"
    verbose_name_plural = "Ingredient Lines"
    fields              = ("source_product", "quantity", "fixed_cost", "order")
    autocomplete_fields = ("source_product",)


class PriceAdjustmentInline(admin.TabularInline):
    model               = PriceAdjustment
    fk_name             = "product"
    extra               = 1
    classes             = ("collapse",)
    verbose_name        = "Adjustment Line"
    verbose_name_plural = "Adjustment Lines"
    fields              = ("label", "adjust_type", "value", "source_product", "order")
    autocomplete_fields = ("source_product",)


@admin.register(ProductBadge, site=falfruit_admin)
class ProductBadgeAdmin(admin.ModelAdmin):
    list_display  = ("swatch", "label", "icon", "color", "is_active", "order")
    list_editable = ("label", "icon", "color", "is_active", "order")
    ordering      = ("order", "label")
    search_fields = ("label",)

    @admin.display(description="Preview")
    def swatch(self, obj):
        bg = obj.color or "#d2691e"
        return format_html(
            '<span style="display:inline-flex;align-items:center;gap:.3em;'
            'background:{};color:{};padding:.25em .7em;border-radius:100px;'
            'font-size:.72rem;font-weight:700;text-transform:uppercase;">{} {}</span>',
            bg, obj.text_color, obj.icon, obj.label)


@admin.register(Product, site=falfruit_admin)
class ProductAdmin(admin.ModelAdmin):
    autocomplete_fields = ("custom_badge",)
    list_display        = ("image_preview", "name", "category", "price_display", "custom_badge", "is_available", "is_active", "order")
    list_editable       = ("is_available", "is_active", "order")
    list_filter         = ("category", "custom_badge", "is_active", "is_available")
    search_fields       = ("name", "description")
    ordering            = ("order",)
    list_select_related = ("category",)
    inlines             = [RecipeIngredientInline, PriceAdjustmentInline]

    prepopulated_fields = {"slug": ("name",)}

    fieldsets = (
        (None, {
            "fields": (
                "name", "slug", "category",
                ("image", "emoji"),
                ("price", "unit"),
                "description", "custom_badge",
                ("is_available", "is_active", "order"),
            ),
        }),
        ("Product Details", {
            "description": "Extra info shown on product cards for better customer experience.",
            "fields": (
                "freshness_note",
                "best_for",
                ("product_type", "is_popular"),
            ),
        }),
        ("Extra Detail", {
            "classes": ("collapse",),
            "fields": ("long_description", "nutrition_info"),
        }),
        ("SEO", {
            "classes": ("collapse",),
            "description": "Leave blank to auto-generate from product name and description.",
            "fields": ("meta_title", "meta_description"),
        }),
        ("Advanced Pricing", {
            "classes": ("collapse",),
            "description": (
                "Automatically calculate this product's price from ingredient costs and adjustments. "
                "Enable the checkbox below to apply the calculated price on each save. "
                "Configure ingredient lines and adjustment lines in the sections beneath."
            ),
            "fields": (
                "auto_price",
                "recipe_price_preview",
            ),
        }),
    )

    readonly_fields = ("recipe_price_preview",)

    def recipe_price_preview(self, obj):
        if not obj or not obj.pk:
            return "—"
        try:
            price = obj.calculate_recipe_price()
        except Exception:
            return "Error calculating"
        if price == 0:
            # format_html() requires at least one arg — passing a bare string
            # raises TypeError and 500s this page.
            return format_html('<span style="color:#999;">{}</span>',
                               "Rs. 0 — add ingredients below")
        return format_html(
            '<strong style="color:#2e7d32;font-size:1.05rem;">Rs. {}</strong>',
            price,
        )
    recipe_price_preview.short_description = "Calculated Price Preview"

    def image_preview(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="height:36px; border-radius:4px; object-fit:cover;"/>', obj.image.url)
        return format_html('<span style="font-size:1.4rem">{}</span>', obj.emoji or "🍎")
    image_preview.short_description = "Photo"

    def price_display(self, obj):
        label = " ⚙" if obj.auto_price else ""
        return f"Rs. {obj.price} / {obj.unit}{label}"
    price_display.short_description = "Price"
    price_display.admin_order_field = "price"


@admin.register(HowStep, site=falfruit_admin)
class HowStepAdmin(admin.ModelAdmin):
    """How It Works — step cards"""
    list_display       = ("number", "icon", "title")
    list_display_links = ("title",)
    list_editable      = ("number",)
    ordering           = ("number",)


# ══════════════════════════════════════════════════════════════════════════════
# 5. BRANCHES
# ══════════════════════════════════════════════════════════════════════════════

class BranchDetailInline(admin.TabularInline):
    model  = BranchDetail
    extra  = 1
    fields = ("icon", "label", "value", "is_active", "order")


@admin.register(Branch, site=falfruit_admin)
class BranchAdmin(admin.ModelAdmin):
    list_display  = ("name", "phone", "show_phone", "address", "operating_hours", "is_active", "order")
    list_editable = ("show_phone", "is_active", "order")
    list_filter   = ("is_active",)
    search_fields = ("name", "address", "phone", "operating_hours")
    inlines       = [BranchDetailInline]


# ══════════════════════════════════════════════════════════════════════════════
# 6. ORDERS
# ══════════════════════════════════════════════════════════════════════════════

# ── BULK STATUS ACTIONS ───────────────────────────────────────────────────────

def _make_status_action(status_value, label):
    def action_fn(modeladmin, request, queryset):
        updated = queryset.update(
            status=status_value,
            status_updated_at=timezone.now(),
        )
        modeladmin.message_user(request, f"{updated} order(s) {label.lower()}.")
    action_fn.__name__ = f"mark_{status_value}"
    action_fn.short_description = label
    return action_fn

mark_pending   = _make_status_action("pending",   "Mark as Pending")
mark_confirmed = _make_status_action("confirmed", "Mark as Confirmed")
mark_delivered = _make_status_action("delivered", "Mark as Delivered")
mark_cancelled = _make_status_action("cancelled", "Mark as Cancelled")


@admin.action(description="Export to Excel")
def export_orders_excel(modeladmin, request, queryset):
    import re as _re
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    if not queryset.exists():
        queryset = Order.objects.order_by("-created_at")

    # ── PARSER ────────────────────────────────────────────────────────────────
    def parse_summary(text):
        location  = ""
        items     = []
        addons    = []
        in_addons = False
        for line in (text or "").splitlines():
            line = line.strip()
            if line.startswith("Location:"):
                location = line[len("Location:"):].strip()
            elif line == "Add-ons:":
                in_addons = True
            elif line.startswith("•"):
                content = line[1:].strip()
                if in_addons:
                    m = _re.match(r'^(.+?)\s*—\s*Rs\.\s*(\d+)\s*$', content)
                    if m:
                        addons.append((m.group(1).strip(), "", int(m.group(2))))
                    else:
                        addons.append((content, "", 0))
                else:
                    m = _re.match(r'^(.+?)\s*\(([^)]+)\)\s*—\s*(Rs\.\s*\d+)\s*$', content)
                    if m:
                        items.append((m.group(1).strip(), m.group(2).strip(), m.group(3).strip()))
                    else:
                        items.append((content, "", ""))
        return location, items, addons

    # ── WORKBOOK ──────────────────────────────────────────────────────────────
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Orders"

    # ── COLUMN WIDTHS ─────────────────────────────────────────────────────────
    col_widths = [18, 16, 16, 14, 20, 28, 14, 14, 12, 14, 14, 8]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # ── STYLE HELPERS ─────────────────────────────────────────────────────────
    hdr_font  = Font(name="Arial", size=10, bold=True, color="1C3A1C")
    hdr_fill  = PatternFill(fill_type="solid", fgColor="D9EAD3")
    hdr_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def _f(bold=False, italic=False, color="000000"):
        return Font(name="Arial", size=9, bold=bold, italic=italic, color=color)

    def _a(h="center", v="center"):
        return Alignment(horizontal=h, vertical=v, wrap_text=False)

    T = Side(style="thin",   color="AAAAAA")   # thin inner separator
    M = Side(style="medium", color="000000")   # medium outer border

    def _b(top=None, bottom=None, left=None, right=None):
        return Border(top=top, bottom=bottom, left=left, right=right)

    # ── HEADER ROW ────────────────────────────────────────────────────────────
    headers = [
        "Order Code", "Date & Time", "Customer Name", "Phone",
        "Location", "Item", "Qty / Weight", "Item Price",
        "Total (Rs.)", "Status", "Branch", "Active",
    ]
    for col, hdr in enumerate(headers, start=1):
        c = ws.cell(row=1, column=col, value=hdr)
        c.font      = hdr_font
        c.fill      = hdr_fill
        c.alignment = hdr_align
    ws.row_dimensions[1].height = 24

    # ── DATA ──────────────────────────────────────────────────────────────────
    current_row = 2

    for order in queryset:
        location, items, addons = parse_summary(order.items_summary)
        all_lines = [("item", *i) for i in items] + [("addon", *a) for a in addons]
        if not all_lines:
            all_lines = [("item", order.items_summary or "", "", "")]

        n_rows    = len(all_lines)
        start_row = current_row
        end_row   = start_row + n_rows - 1
        single    = (n_rows == 1)
        dt_naive  = timezone.localtime(order.created_at).replace(tzinfo=None)

        # ── Write cell values ─────────────────────────────────────────────────
        for i, line_data in enumerate(all_lines):
            row      = current_row
            is_first = (i == 0)
            is_addon = (line_data[0] == "addon")
            item_name, item_qty, item_price = line_data[1], line_data[2], line_data[3]

            ws.row_dimensions[row].height = 17

            if is_first:
                c = ws.cell(row=row, column=1, value=order.order_code or "")
                c.font = _f(bold=True); c.alignment = _a()
                c = ws.cell(row=row, column=2, value=dt_naive)
                c.font = _f(bold=True); c.number_format = r'dd/mm/yyyy\ hh:mm'; c.alignment = _a()
                c = ws.cell(row=row, column=3, value=order.customer_name)
                c.font = _f(bold=True); c.alignment = _a()
                c = ws.cell(row=row, column=4, value=order.customer_phone)
                c.font = _f(bold=True); c.alignment = _a()
                c = ws.cell(row=row, column=9, value=float(order.total_price))
                c.font = _f(bold=True); c.number_format = "#,##0"; c.alignment = _a()
                c = ws.cell(row=row, column=10, value=order.get_status_display())
                c.font = _f(); c.alignment = _a()
                c = ws.cell(row=row, column=11, value=order.branch.name if order.branch else "")
                c.font = _f(); c.alignment = _a()
                c = ws.cell(row=row, column=12, value="Yes" if order.is_active else "No")
                c.font = _f(); c.alignment = _a()

            c = ws.cell(row=row, column=5, value=location if is_first else None)
            c.font = _f(bold=True, color="2D5016") if is_first else _f()
            c.alignment = _a()

            c = ws.cell(row=row, column=6, value=item_name)
            c.font = _f(italic=is_addon, color="666666" if is_addon else "000000")
            c.alignment = _a(h="left")

            c = ws.cell(row=row, column=7, value=item_qty)
            c.font = _f(italic=is_addon, color="666666" if is_addon else "000000")
            c.alignment = _a()

            if is_addon:
                try:
                    price_val = int(item_price) if item_price != "" else 0
                except (ValueError, TypeError):
                    price_val = item_price
                c = ws.cell(row=row, column=8, value=price_val)
                c.font = _f(italic=True, color="666666")
            else:
                c = ws.cell(row=row, column=8, value=item_price)
                c.font = _f()
            c.alignment = _a()

            current_row += 1

        # ── Merge vertically for multi-row orders ─────────────────────────────
        if not single:
            for col in [1, 2, 3, 4, 9, 10, 11, 12]:
                ws.merge_cells(
                    start_row=start_row, start_column=col,
                    end_row=end_row,     end_column=col,
                )

        # ── Apply borders ─────────────────────────────────────────────────────
        #
        # Merged cols (A,B,C,D,I,J,K,L): border set on anchor only.
        #   top    = always medium (outer box top edge)
        #   bottom = medium for single-row orders, thin for multi-row merged cell
        #   left   = medium on col A, thin elsewhere
        #   right  = medium on col L, thin elsewhere
        #
        for col in [1, 2, 3, 4, 9, 10, 11, 12]:
            left  = M if col == 1  else T
            right = M if col == 12 else T
            bot   = M if single else T
            ws.cell(row=start_row, column=col).border = _b(top=M, bottom=bot, left=left, right=right)
            ws.cell(row=start_row, column=col).alignment = _a()

        # Non-merged cols (E,F,G,H): border per row.
        #
        #   Col E (location):
        #     top    = medium on first row, none on middle/last
        #     bottom = medium on first and last rows, none on middle rows
        #
        #   Cols F,G,H (item cols — always have inner thin borders):
        #     top    = medium on first row, thin on middle/last
        #     bottom = medium on last row (including single), thin on first/middle
        #
        for i in range(n_rows):
            row      = start_row + i
            is_first = (i == 0)
            is_last  = (i == n_rows - 1)

            top_e = M if is_first              else None
            bot_e = M if (is_first or is_last) else None
            ws.cell(row=row, column=5).border = _b(top=top_e, bottom=bot_e, left=T, right=T)

            top_fgh = M if is_first else T
            bot_fgh = M if is_last  else T
            for col in [6, 7, 8]:
                ws.cell(row=row, column=col).border = _b(top=top_fgh, bottom=bot_fgh, left=T, right=T)

    ws.freeze_panes = "A2"

    date_str = timezone.localdate().strftime("%Y%m%d")
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="falfruit_orders_{date_str}.xlsx"'
    wb.save(response)
    return response


class OrderItemInline(admin.TabularInline):
    model               = OrderItem
    extra               = 1
    autocomplete_fields = ("product",)
    fields              = ("product", "name", "quantity", "unit", "unit_price", "line_total_display", "is_addon")
    readonly_fields     = ("line_total_display",)
    verbose_name        = "Item"
    verbose_name_plural = "Items — pick a product and a quantity; name/unit/price fill in automatically on save"

    def line_total_display(self, obj):
        if obj and obj.pk:
            return f"Rs. {obj.line_total}"
        return "—"
    line_total_display.short_description = "Line Total"

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        # Strip the little add / edit / delete / view "related object" icons next
        # to the Product picker. On an order you only PICK an existing product —
        # those icons let staff edit or even DELETE a catalogue product from
        # here, which has no business happening on an order edit page.
        # Must hook formfield_for_dbfield (not _foreignkey): Django wraps the
        # widget with RelatedFieldWidgetWrapper — which carries the can_*_related
        # flags — only after formfield_for_foreignkey has returned.
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "product" and getattr(field, "widget", None) is not None:
            w = field.widget
            for attr in ("can_add_related", "can_change_related",
                         "can_delete_related", "can_view_related"):
                if hasattr(w, attr):
                    setattr(w, attr, False)
        return field


@admin.register(Order, site=falfruit_admin)
class OrderAdmin(admin.ModelAdmin):
    list_display        = ("order_code", "id", "customer_name", "customer_phone", "branch", "total_price", "order_preview", "status", "note_flag", "is_active", "created_at")
    list_editable       = ("status", "is_active")
    list_filter         = ("status", "is_active", "branch")
    search_fields       = ("order_code", "customer_name", "customer_phone", "items_summary")
    readonly_fields     = ("order_code", "created_at", "status_updated_at")
    date_hierarchy      = "created_at"
    list_select_related = ("branch",)
    actions             = [export_orders_excel, mark_pending, mark_confirmed, mark_delivered, mark_cancelled]
    inlines             = [OrderItemInline]
    autocomplete_fields = ("user", "promo_code", "branch")

    fieldsets = (
        ("Customer & Delivery", {
            "fields": ("customer_name", "customer_phone", "delivery_address", "branch"),
        }),
        ("Status", {
            "fields": (("status", "is_active"),),
        }),
        ("Amounts", {
            "description": "When the order has item rows below, the total and the "
                           "summary text are recomputed automatically on save — no manual math needed.",
            "fields": (("total_price", "discount_amount"), "promo_code"),
        }),
        ("Raw Items Text", {
            "classes": ("collapse",),
            "description": "Auto-generated from the item rows. Only edit this directly "
                           "for old orders that have no item rows.",
            "fields": ("items_summary",),
        }),
        ("Internal notes (staff only)", {
            "description": "Visible to staff here only — the customer NEVER sees this on "
                           "their order page. Record why an order was cancelled, a bill "
                           "number, delivery remarks, anything.",
            "fields": ("bill_number", "admin_note"),
        }),
        ("Meta", {
            "classes": ("collapse",),
            "fields": ("order_code", "user", "created_at", "status_updated_at"),
        }),
    )

    @admin.display(description="Note")
    def note_flag(self, obj):
        # A quiet marker so staff can spot orders that carry an internal note.
        marks = []
        if (obj.bill_number or "").strip(): marks.append("🧾")
        if (obj.admin_note or "").strip():  marks.append("📝")
        return " ".join(marks) or "—"

    def save_related(self, request, form, formsets, change):
        # Runs after the inline item rows are saved — recompute the total and
        # regenerate the summary text from them (no-op for legacy text orders).
        super().save_related(request, form, formsets, change)
        form.instance.rebuild_from_items()

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        # Drop the redundant "Save and add another" button — you rarely create
        # orders back-to-back from the admin. "Save" and "Save and continue
        # editing" remain.
        extra_context = extra_context or {}
        extra_context["show_save_and_add_another"] = False
        return super().changeform_view(request, object_id, form_url, extra_context)

    def order_preview(self, obj):
        return Truncator(obj.items_summary).chars(60)
    order_preview.short_description = "Items"


# ══════════════════════════════════════════════════════════════════════════════
# 7. REVIEWS & FEEDBACK
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(Testimonial, site=falfruit_admin)
class TestimonialAdmin(admin.ModelAdmin):
    list_display  = ("author_name", "author_location", "stars", "review_preview", "is_active", "order")
    list_editable = ("is_active", "order")
    list_filter   = ("stars", "is_active")
    search_fields = ("author_name", "author_location")

    def review_preview(self, obj):
        return Truncator(obj.text).chars(55)
    review_preview.short_description = "Review"


@admin.action(description="Approve & push to Testimonials")
def approve_feedback(modeladmin, request, queryset):
    for obj in queryset:
        obj.approve()


@admin.register(FeedbackSubmission, site=falfruit_admin)
class FeedbackSubmissionAdmin(admin.ModelAdmin):
    list_display    = ("name", "phone", "stars", "short_message", "is_approved", "created_at")
    list_filter     = ("stars", "is_approved")
    search_fields   = ("name", "phone")
    readonly_fields = ("name", "phone", "stars", "message", "created_at")
    actions         = [approve_feedback]
    ordering        = ("-created_at",)

    def short_message(self, obj):
        return Truncator(obj.message).chars(60)
    short_message.short_description = "Message"

    def has_add_permission(self, request):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 8. FOOTER NAVIGATION
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(FooterLink, site=falfruit_admin)
class FooterLinkAdmin(admin.ModelAdmin):
    list_display  = ("label", "column", "url", "order", "open_new_tab")
    list_editable = ("order", "open_new_tab")
    list_filter   = ("column",)


# ══════════════════════════════════════════════════════════════════════════════
# 9. CART ADD-ONS / PRICING EXTRAS
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(PricingExtra, site=falfruit_admin)
class PricingExtraAdmin(admin.ModelAdmin):
    """
    Admin-controlled fixed cart charges applied to every order.
    Toggle is_active to show/hide without deleting. Use order to control display order.
    """
    list_display  = ("name", "price_display", "is_active", "order")
    list_editable = ("is_active", "order")
    list_filter   = ("is_active",)
    search_fields = ("name",)
    ordering      = ("order", "name")

    def price_display(self, obj):
        return format_html("Rs. {}", obj.price)
    price_display.short_description = "Price"
    price_display.admin_order_field = "price"


# ══════════════════════════════════════════════════════════════════════════════
# 10. ABOUT PAGE
# ══════════════════════════════════════════════════════════════════════════════

class AboutImageInline(admin.TabularInline):
    model               = AboutImage
    extra               = 1
    fields              = ("image", "image_preview", "caption", "order")
    readonly_fields     = ("image_preview",)

    def image_preview(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="height:60px;border-radius:4px;object-fit:cover;"/>', obj.image.url)
        return "—"
    image_preview.short_description = "Preview"


@admin.register(AboutPage, site=falfruit_admin)
class AboutPageAdmin(admin.ModelAdmin):
    readonly_fields = ("hero_image_preview",)
    fieldsets = (
        ("Hero Background", {
            "description": "Upload a photo or video to show behind the page title. If both are set, the video takes priority.",
            "fields": (("hero_image", "hero_image_preview"), "hero_video"),
        }),
        ("Hero Stats — the 3 badges under the title", {
            "description": "Editable credential strip. Clear a label to hide that stat; clear all three to hide the strip.",
            "fields": (("stat_1_num", "stat_1_label"),
                       ("stat_2_num", "stat_2_label"),
                       ("stat_3_num", "stat_3_label")),
        }),
        ("Section 1 — Where We Source Our Fruits", {
            "description": "Text + 3 photo cards. Upload one photo per card.",
            "fields": (("card_1_label", "card_1_desc"), ("card_2_label", "card_2_desc"), ("card_3_label", "card_3_desc"), "sourcing_story", "photo_farmers", "photo_farms", "photo_quality_check"),
        }),
        ("Section 2 — Delivery Speed & Freshness", {
            "description": "Photo appears on the LEFT, text on the RIGHT.",
            "fields": ("logistics_text", "photo_logistics"),
        }),
        ("Section 3 — Fresher Than the Market", {
            "description": "Text appears on the LEFT, photo on the RIGHT.",
            "fields": ("quality_pricing_text", "photo_quality"),
        }),
        ("Section 4 — Your Trust, Our Promise", {
            "description": "Photo appears on the LEFT, text + trust bullets on the RIGHT.",
            "fields": ("online_presence_text", "photo_trust"),
        }),
        ("Section 4 — Trust Bullets (up to 4, leave title blank to hide)", {
            "description": "Each bullet has a bold title and a short supporting line. Write in your own voice. Leave a title blank to hide that bullet on the site.",
            "fields": (
                ("trust_1_title", "trust_1_body"),
                ("trust_2_title", "trust_2_body"),
                ("trust_3_title", "trust_3_body"),
                ("trust_4_title", "trust_4_body"),
            ),
        }),
        ("Team & Branch Photos Section", {
            "description": "Text shown alongside the staff/branch photos gallery at the bottom. Add gallery images using the panel below.",
            "fields": ("visual_paragraph",),
        }),
    )
    inlines = [AboutImageInline]

    def hero_image_preview(self, obj):
        if obj.hero_image:
            return format_html(
                '<img src="{}" style="height:80px;width:200px;border-radius:8px;object-fit:cover;"/>',
                obj.hero_image.url,
            )
        return "—"
    hero_image_preview.short_description = "Preview"

    def changelist_view(self, request, extra_context=None):
        obj = AboutPage.load()
        return HttpResponseRedirect(
            reverse("admin:core_aboutpage_change", args=[obj.pk])
        )

    def has_add_permission(self, request):
        return not AboutPage.objects.exists()


    def has_delete_permission(self, request, obj=None):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 11. DELIVERY INFO
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(DeliveryInfo, site=falfruit_admin)
class DeliveryInfoAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Page Intro", {
            "description": (
                "The warm welcome paragraph at the very top of the Delivery & FAQ page. "
                "Heads up — the FAQ questions live under “FAQ Items”, and the "
                "Terms / Refund / Privacy / Payment text lives under “Policies Page”."
            ),
            "fields": ("intro_text",),
        }),
        ("Bottom ‘Ready to order’ box", {
            "description": "The green box at the very bottom of the Delivery & FAQ page.",
            "fields": ("cta_title", "cta_text"),
        }),
        ("Delivery Schedule Cards", {
            "description": "The two timing cards on the Delivery & FAQ page. The NOTE is "
                           "the cut-off time shown in bold; the DETAIL is the one-line "
                           "promise under it. Leave a detail blank to hide that line. "
                           "Keep the cut-off times ONLY in the notes — repeating them in "
                           "the intro line is how they go stale.",
            "fields": (
                "windows_intro",
                ("same_day_note", "same_day_detail"),
                ("next_day_note", "next_day_detail"),
            ),
        }),
        ("Coverage & Timing", {
            "fields": ("areas_covered",),
        }),
        ("Charges", {
            "description": "The charge is HIDDEN by default. Only tick 'Show delivery "
                           "charge' if you have one flat rate for everywhere you "
                           "deliver. If it varies by area, leave it off — one "
                           "site-wide number would be wrong for most customers.",
            "fields": (("show_delivery_charge", "delivery_charge"),),
        }),
        ("Notes / Instructions", {
            "fields": ("notes",),
        }),
        ("Map Embed (optional)", {
            "classes": ("collapse",),
            # NOTE: admin fieldset descriptions are rendered as raw HTML. A literal
            # <iframe> here becomes a real, unclosed iframe element that swallows the
            # rest of the page — including the Save button. Keep tags escaped.
            "description": "Paste a Google Maps &lt;iframe&gt; embed code here. Leave blank to hide the map.",
            "fields": ("map_embed",),
        }),
    )

    def changelist_view(self, request, extra_context=None):
        obj = DeliveryInfo.load()
        return HttpResponseRedirect(
            reverse("admin:core_deliveryinfo_change", args=[obj.pk])
        )

    def has_add_permission(self, request):
        return not DeliveryInfo.objects.exists()


    def has_delete_permission(self, request, obj=None):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 11b. BRANCHES / CONTACT PAGE
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(ContactPage, site=falfruit_admin)
class ContactPageAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Page Intro", {
            "description": (
                "The warm welcome paragraph near the top of the Branches page. "
                "Heads up — the branch locations themselves are managed under "
                "“Physical Branches”, and the WhatsApp / phone / email cards come "
                "from Site Settings → Contact & Social Links."
            ),
            "fields": ("intro_text",),
        }),
        ("‘To your door’ band", {
            "description": "The headline + line in the green band lower on the Branches page.",
            "fields": ("bridge_title", "bridge_sub"),
        }),
    )

    def changelist_view(self, request, extra_context=None):
        obj = ContactPage.load()
        return HttpResponseRedirect(
            reverse("admin:core_contactpage_change", args=[obj.pk])
        )

    def has_add_permission(self, request):
        return not ContactPage.objects.exists()


    def has_delete_permission(self, request, obj=None):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 12. FAQ ITEMS
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(FAQItem, site=falfruit_admin)
class FAQItemAdmin(admin.ModelAdmin):
    list_display  = ("question_preview", "is_active", "order")
    list_editable = ("is_active", "order")
    ordering      = ("order",)
    search_fields = ("question", "answer")

    def question_preview(self, obj):
        return Truncator(obj.question).chars(70)
    question_preview.short_description = "Question"


# ══════════════════════════════════════════════════════════════════════════════
# 13. POLICY PAGE
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(PolicyPage, site=falfruit_admin)
class PolicyPageAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Terms & Conditions", {"fields": ("terms_conditions",)}),
        ("Refund Policy",      {"fields": ("refund_policy",)}),
        ("Privacy Policy",     {"fields": ("privacy_policy",)}),
        ("Payment Policy",     {"fields": ("payment_policy",)}),
    )

    def changelist_view(self, request, extra_context=None):
        obj = PolicyPage.load()
        return HttpResponseRedirect(
            reverse("admin:core_policypage_change", args=[obj.pk])
        )

    def has_add_permission(self, request):
        return not PolicyPage.objects.exists()


    def has_delete_permission(self, request, obj=None):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 14. PASSWORD RESET REQUESTS
# ══════════════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════════════
# 15. USER PROFILES & SAVED ADDRESSES
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(UserProfile, site=falfruit_admin)
class UserProfileAdmin(admin.ModelAdmin):
    list_display  = ("user", "phone", "delivery_zone", "short_map_link")
    search_fields = ("user__first_name", "user__email", "phone")
    readonly_fields = ("user",)
    list_select_related = ("delivery_zone",)

    def short_map_link(self, obj):
        return obj.map_link[:60] if obj.map_link else "—"
    short_map_link.short_description = "Map Link"

    def has_add_permission(self, request):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 16. VACANCY PAGE
# ══════════════════════════════════════════════════════════════════════════════

class VacancyListingInline(admin.StackedInline):
    """
    Job openings edited INSIDE the Vacancy Page screen. Previously they were a
    separate sidebar entry, so managing one page meant visiting two screens
    ("Vacancy Page" and "Vacancies") with no hint that they were related.
    Same pattern as About Page's image gallery inline.
    """
    model   = VacancyListing
    extra   = 0
    ordering = ("-created_at",)
    readonly_fields = ("created_at",)
    fields  = (("title", "is_active"), ("job_type", "location"),
               "description", "how_to_apply")


@admin.register(VacancyPage, site=falfruit_admin)
class VacancyPageAdmin(admin.ModelAdmin):
    fieldsets = (
        (None, {
            "description": "Controls the /vacancy/ page. Turn 'Is hiring' OFF to show "
                           "the 'no open positions' message and hide every role below, "
                           "without deleting them.",
            "fields": ("is_hiring", "intro_text"),
        }),
    )
    inlines = [VacancyListingInline]

    def changelist_view(self, request, extra_context=None):
        obj = VacancyPage.load()
        return HttpResponseRedirect(
            reverse("admin:core_vacancypage_change", args=[obj.pk])
        )

    def has_add_permission(self, request):
        return not VacancyPage.objects.exists()


    def has_delete_permission(self, request, obj=None):
        return False


# NOTE: VacancyListing has no standalone admin entry on purpose — roles are
# edited as an inline inside Vacancy Page above, so one page = one screen.


# ══════════════════════════════════════════════════════════════════════════════
# 17. PROMO CODES
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(PromoCode, site=falfruit_admin)
class PromoCodeAdmin(admin.ModelAdmin):
    list_display  = ("code", "discount_type", "discount_value", "min_order_amount",
                     "uses_count", "max_uses", "valid_from", "valid_until", "is_active")
    list_editable = ("is_active",)
    list_filter   = ("discount_type", "is_active")
    search_fields = ("code",)
    readonly_fields = ("uses_count", "created_at")
    ordering      = ("-created_at",)

    fieldsets = (
        (None, {"fields": ("code", "discount_type", "discount_value", "min_order_amount", "is_active")}),
        ("Usage Limits", {"fields": ("max_uses", "uses_count")}),
        ("Validity", {"fields": (("valid_from", "valid_until"),)}),
        ("Meta", {"classes": ("collapse",), "fields": ("created_at",)}),
    )


# ══════════════════════════════════════════════════════════════════════════════
# 18a. SMS SETTINGS + OTP
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(SmsSettings, site=falfruit_admin)
class SmsSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Switch", {
            "fields": ("enabled",),
            "description": "Master switch for OTP delivery over SMS. Turn off "
                           "to fall back to email-only reset codes.",
        }),
        ("Gateway", {
            "description": "Provider = 'Log only' writes each SMS to Error Logs "
                           "(as INFO) instead of sending — perfect for testing "
                           "the forgot-password flow before wiring the real API.",
            "fields": ("provider", "api_url", "api_token", "sender_id"),
        }),
        ("Request shape (Generic HTTP gateway)", {
            "classes": ("collapse",),
            "description": "Only used when Provider is 'Generic HTTP gateway'. "
                           "Sparrow SMS uses fixed parameter names.",
            "fields": ("http_method", "token_param", "sender_param",
                       "to_param", "message_param", "extra_params"),
        }),
        ("Message & safety", {
            "fields": ("message_template", "daily_send_limit"),
        }),
    )

    def changelist_view(self, request, extra_context=None):
        obj = SmsSettings.load()
        return HttpResponseRedirect(reverse("admin:core_smssettings_change", args=[obj.pk]))

    def has_add_permission(self, request):
        return not SmsSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Otp, site=falfruit_admin)
class OtpAdmin(admin.ModelAdmin):
    list_display    = ("user", "channel", "destination_masked", "used", "attempts",
                       "created_at", "expires_at")
    list_filter     = ("channel", "used", "created_at")
    search_fields   = ("user__username", "user__email", "destination")
    readonly_fields = ("user", "channel", "destination", "code", "attempts",
                       "used", "created_at", "expires_at")
    ordering        = ("-created_at",)

    def has_add_permission(self, request):
        return False

    def destination_masked(self, obj):
        d = obj.destination or ""
        if obj.channel == "sms":
            return "***" + d[-4:] if len(d) >= 4 else "***"
        name, _, dom = d.partition("@")
        return (name[:2] + "***@" + dom) if dom else "***"
    destination_masked.short_description = "Sent to"


# ══════════════════════════════════════════════════════════════════════════════
# 18b. ERROR LOG
# ══════════════════════════════════════════════════════════════════════════════

@admin.action(description="Mark selected errors as resolved")
def mark_errors_resolved(modeladmin, request, queryset):
    n = queryset.update(resolved=True)
    modeladmin.message_user(request, f"{n} error(s) marked resolved.")


@admin.register(ErrorLog, site=falfruit_admin)
class ErrorLogAdmin(admin.ModelAdmin):
    list_display    = ("level", "source", "message_preview", "count", "url_short",
                       "resolved", "last_seen")
    list_filter     = ("level", "source", "resolved", "last_seen")
    search_fields   = ("message", "traceback", "url", "user_agent", "fingerprint")
    date_hierarchy  = "last_seen"
    readonly_fields = ("fingerprint", "level", "source", "message", "traceback_pre",
                       "url", "user_agent", "ip_address", "user", "count",
                       "first_seen", "last_seen", "notified_at")
    actions         = [mark_errors_resolved]
    ordering        = ("-last_seen",)

    fieldsets = (
        ("What happened", {
            "fields": ("level", "source", "message", "traceback_pre"),
        }),
        ("Where", {
            "fields": ("url", "user_agent", "ip_address", "user"),
        }),
        ("Stats", {
            "fields": ("count", "first_seen", "last_seen", "notified_at", "fingerprint"),
        }),
        ("Status", {
            "fields": ("resolved",),
        }),
    )

    # Only the resolved flag is editable
    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields

    def has_add_permission(self, request):
        return False   # created by the logging pipeline, never by hand

    def message_preview(self, obj):
        return Truncator(obj.message).chars(80)
    message_preview.short_description = "Message"

    def url_short(self, obj):
        return Truncator(obj.url).chars(50) if obj.url else "—"
    url_short.short_description = "URL"

    def traceback_pre(self, obj):
        return format_html(
            '<pre style="max-height:420px; overflow:auto; white-space:pre-wrap; '
            'background:#111; color:#eee; padding:10px; border-radius:4px; '
            'font-size:0.78rem; line-height:1.5;">{}</pre>',
            obj.traceback or "(no traceback captured)",
        )
    traceback_pre.short_description = "Traceback / stack"


# ══════════════════════════════════════════════════════════════════════════════
# 19. CONTACT MESSAGES
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(ContactMessage, site=falfruit_admin)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display    = ("name", "email", "phone", "subject_preview", "status", "created_at")
    list_editable   = ("status",)
    list_filter     = ("status",)
    search_fields   = ("name", "email", "phone", "subject", "message")
    readonly_fields = ("name", "email", "phone", "subject", "message", "created_at")
    ordering        = ("-created_at",)

    def subject_preview(self, obj):
        return Truncator(obj.subject).chars(50)
    subject_preview.short_description = "Subject"

    def has_add_permission(self, request):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 20. DELIVERY ZONES
# ══════════════════════════════════════════════════════════════════════════════

# Delivery Zones intentionally NOT registered in admin — the model is still
# used internally for optional address->zone inference, but the owner does
# not manage zones by hand (checkout no longer has a zone picker).

# ══════════════════════════════════════════════════════════════════════════════
# 21. DJANGO AUTH  (Users & Groups — owner accounts are shielded)
# ══════════════════════════════════════════════════════════════════════════════

def _protected_usernames():
    """Usernames that may not be seen or edited by anyone else in the admin."""
    from django.conf import settings as dj_settings
    return {u.strip() for u in getattr(dj_settings, "PROTECTED_SUPERUSERS", []) if u.strip()}


def _is_db_god(user_obj):
    """True if this user carries the in-panel God switch (UserProfile.is_god)."""
    if not user_obj or not getattr(user_obj, "pk", None):
        return False
    try:
        return bool(user_obj.profile.is_god)
    except Exception:            # no profile row, or DB hiccup — not a god
        return False


def _is_protected(user_obj):
    """A user is a 'god' (hidden, locked, undeletable) if their username is in
    the env-controlled PROTECTED_SUPERUSERS floor OR they carry the in-panel
    God switch. The env floor guarantees there is always at least one god that
    the UI can never remove, so nobody can lock everyone out."""
    if not user_obj:
        return False
    if getattr(user_obj, "username", None) in _protected_usernames():
        return True
    return _is_db_god(user_obj)


def _is_env_god(user_obj):
    """God via the permanent env floor — cannot be un-godded from the UI."""
    return bool(user_obj) and getattr(user_obj, "username", None) in _protected_usernames()


class GodUserChangeForm(UserChangeForm):
    """Adds the God switch to the user change form. Declared here so the modelform
    is valid; it is only rendered when a god viewer's fieldset includes it."""
    god_switch = forms.BooleanField(
        required=False, label="God (top-level owner)",
        help_text="Only a god sees this. Tick to make this account a hidden, locked, "
                  "undeletable owner; untick to relinquish. Accounts protected in server "
                  "config stay god regardless.")

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        inst = getattr(self, "instance", None)
        if inst and inst.pk:
            self.fields["god_switch"].initial = _is_db_god(inst)
            if _is_env_god(inst):
                self.fields["god_switch"].initial = True
                self.fields["god_switch"].disabled = True
                self.fields["god_switch"].help_text = (
                    "This account is a permanent god via server config; it cannot be "
                    "changed here.")


class ProtectedUserAdmin(UserAdmin):
    """
    Shields the owner account(s) named in settings.PROTECTED_SUPERUSERS.

    An owner row is invisible to every other account — it is filtered out of
    the changelist, so its id never appears in a URL to guess at — and even
    with a hand-typed URL it cannot be opened, edited, demoted, or deleted.
    The owner can still manage their own account normally.

    Permission-bearing fields (is_superuser, is_staff, groups,
    user_permissions) are read-only for everyone except an owner, so a staff
    account with 'change user' rights cannot escalate itself or anyone else.
    """
    PERMISSION_FIELDS = ("is_superuser", "is_staff", "is_active",
                         "groups", "user_permissions")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if _is_protected(request.user):
            return qs
        # Non-gods never see a god — env-floor gods (by username) OR in-panel
        # gods (UserProfile.is_god).
        return qs.exclude(username__in=_protected_usernames()).exclude(profile__is_god=True)

    # ── The in-panel God switch ────────────────────────────────────────────────
    # god_switch is declared on GodUserChangeForm (below) so the modelform is
    # valid; it is only PLACED in a fieldset — and thus only rendered — for a god
    # viewer on a change page. Non-gods never see it, and their saves never touch
    # god status (guarded in save_model).
    form = GodUserChangeForm

    def get_fieldsets(self, request, obj=None):
        fs = super().get_fieldsets(request, obj)
        if _is_protected(request.user) and obj is not None:
            fs = tuple(fs) + (("Owner", {"fields": ("god_switch",)}),)
        return fs

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        # Only a god may change god status, only via the rendered (non-disabled)
        # switch, and never for an env-floor god.
        if (_is_protected(request.user) and "god_switch" in form.fields
                and not form.fields["god_switch"].disabled
                and not _is_env_god(obj)):
            want = bool(form.cleaned_data.get("god_switch"))
            from .models import UserProfile
            prof, _ = UserProfile.objects.get_or_create(user=obj)
            if prof.is_god != want:
                prof.is_god = want
                prof.save(update_fields=["is_god"])

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        # Only an owner may hand out staff/superuser status or permissions.
        if not _is_protected(request.user):
            ro += [f for f in self.PERMISSION_FIELDS if f not in ro]
        return tuple(ro)

    def has_view_permission(self, request, obj=None):
        if _is_protected(obj) and not _is_protected(request.user):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if _is_protected(obj) and not _is_protected(request.user):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        # Owner accounts are never deletable from the admin — not even by the
        # owner, so a misclick can't lock everyone out of the site.
        if _is_protected(obj):
            return False
        return super().has_delete_permission(request, obj)


class ProtectedUserProfileAdmin(UserProfileAdmin):
    """Hide the owner's customer profile row the same way."""

    def get_exclude(self, request, obj=None):
        # God status is set ONLY on the User change page (gated to gods). Never
        # expose is_god on the profile form, or a non-god superuser could tick
        # it here and self-escalate.
        ex = list(super().get_exclude(request, obj) or [])
        if "is_god" not in ex:
            ex.append("is_god")
        return ex

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if _is_protected(request.user):
            return qs
        return qs.exclude(user__username__in=_protected_usernames())

    def has_view_permission(self, request, obj=None):
        if obj and _is_protected(obj.user) and not _is_protected(request.user):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if obj and _is_protected(obj.user) and not _is_protected(request.user):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj and _is_protected(obj.user):
            return False
        return super().has_delete_permission(request, obj)


falfruit_admin.unregister(UserProfile)
falfruit_admin.register(UserProfile, ProtectedUserProfileAdmin)
falfruit_admin.register(User,  ProtectedUserAdmin)
falfruit_admin.register(Group, GroupAdmin)


# ══════════════════════════════════════════════════════════════════════════════
# 11b. DISCOUNTS / SALES
# ══════════════════════════════════════════════════════════════════════════════
@admin.register(DiscountCampaign, site=falfruit_admin)
class DiscountCampaignAdmin(admin.ModelAdmin):
    list_display        = ("name", "percent", "live_flag", "is_active",
                           "starts_at", "ends_at", "coverage")
    list_editable       = ("is_active",)
    list_filter         = ("is_active",)
    search_fields       = ("name",)
    filter_horizontal   = ("categories", "products")
    autocomplete_fields = ()
    fieldsets = (
        (None, {
            "fields": ("name", "percent", "is_active"),
            "description": "Turn the sale on with the switch. Percent is 1–90 off.",
        }),
        ("What it applies to", {
            "description": "Pick whole categories and/or specific products. A product "
                           "in more than one live sale gets the biggest discount.",
            "fields": ("categories", "products"),
        }),
        ("Schedule (optional)", {
            "classes": ("collapse",),
            "description": "Leave blank to control the sale purely with the switch above. "
                           "Set a window to auto start/stop for the occasion.",
            "fields": (("starts_at", "ends_at"),),
        }),
        ("Storefront display", {
            "fields": ("badge_label", ("badge_color", "text_color"), "show_banner", "banner_text"),
            "description": "Badge shows on each discounted card. The banner is the "
                           "site-wide bar. Leave text blank for sensible defaults.",
        }),
    )

    @admin.display(description="Live now?", boolean=True)
    def live_flag(self, obj):
        return obj.is_live()

    @admin.display(description="Applies to")
    def coverage(self, obj):
        c = obj.categories.count()
        p = obj.products.count()
        parts = []
        if c: parts.append(f"{c} categor{'y' if c == 1 else 'ies'}")
        if p: parts.append(f"{p} product{'' if p == 1 else 's'}")
        return ", ".join(parts) or "—"


# ══════════════════════════════════════════════════════════════════════════════
# 12. ADMIN ACTIVITY LOG  (read-only audit trail, owner-only)
# ══════════════════════════════════════════════════════════════════════════════
from django.contrib.admin.models import LogEntry, ADDITION, CHANGE, DELETION


@admin.register(LogEntry, site=falfruit_admin)
class LogEntryAdmin(admin.ModelAdmin):
    """
    Who did what in the admin, at a glance — every add/change/delete Django
    records, with the account and a plain-English summary. Fully read-only: it
    is an audit trail, so nobody can add, edit, or delete rows from here.

    Owner-only (superuser / protected god) because it spans every model and
    names accounts — not something regular staff should browse.

    NOTE: this shows actions taken THROUGH the admin. Background/API changes
    (e.g. a customer cancelling their own order, or a management command) do not
    write LogEntry rows, so an absence here is itself a signal.
    """
    date_hierarchy      = "action_time"
    list_display        = ("action_time", "user", "action_label", "content_type",
                           "object_repr", "change_summary")
    list_filter         = ("action_flag", "content_type", "user")
    search_fields       = ("object_repr", "change_message", "user__username")
    list_select_related = ("user", "content_type")

    @admin.display(description="Action")
    def action_label(self, obj):
        return {ADDITION: "➕ Added", CHANGE: "✏️ Changed",
                DELETION: "❌ Deleted"}.get(obj.action_flag, obj.action_flag)

    @admin.display(description="Details")
    def change_summary(self, obj):
        return Truncator(obj.get_change_message()).chars(90) or "—"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        # Owner-only — the audit log exposes every account's actions.
        u = getattr(request, "user", None)
        return bool(u and (getattr(u, "is_superuser", False) or _is_protected(u)))

    def has_module_permission(self, request):
        return self.has_view_permission(request)
