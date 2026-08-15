from django.urls import path
from . import views

urlpatterns = [
    path("",                      views.home,               name="home"),
    path("about/",                views.about,              name="about"),
    path("info/",                 views.info,               name="info"),
    path("contact/",              views.contact,            name="contact"),
    path("orders/<str:order_code>/", views.order_tracking,  name="order-tracking"),
    path("login/",                views.login_view,         name="login"),
    path("logout/",               views.logout_view,        name="logout"),
    path("register/",             views.register_view,      name="register"),
    path("forgot-password/",        views.forgot_password,        name="forgot-password"),
    path("forgot-password/verify/", views.forgot_password_verify, name="forgot-password-verify"),
    path("dashboard/",            views.dashboard_view,     name="dashboard"),
    path("api/products/",         views.products_api,       name="products-api"),
    path("api/order/",            views.order_api,          name="order-api"),
    path("api/order/<str:order_code>/cancel/", views.cancel_order_api, name="cancel-order-api"),
    path("api/feedback/",         views.feedback_api,       name="feedback-api"),
    path("api/promo/validate/",   views.promo_validate_api, name="promo-validate-api"),
    path("api/set-zone/",         views.set_zone_api,       name="set-zone-api"),
    path("api/claim-account/",    views.claim_account_api,  name="claim-account-api"),
    path("api/checkout-login/",   views.checkout_login_api, name="checkout-login-api"),
    path("vacancy/",              views.vacancy,            name="vacancy"),
    path("products/<slug:slug>/", views.product_detail,     name="product-detail"),
    path("category/<slug:slug>/", views.category_detail,    name="category-detail"),
    path("api/error-report/",     views.error_report_api,   name="error-report-api"),
]
