from django.urls import path
from . import views

urlpatterns = [
    path("",                      views.home,               name="home"),
    path("shop/",                 views.shop,               name="shop"),
    path("shop/<slug:slug>/",     views.shop_category,      name="shop-category"),
    path("about/",                views.about,              name="about"),
    path("info/",                 views.info,               name="info"),
    path("login/",                views.login_view,         name="login"),
    path("logout/",               views.logout_view,        name="logout"),
    path("register/",             views.register_view,      name="register"),
    path("dashboard/",            views.dashboard_view,     name="dashboard"),
    path("api/products/",         views.products_api,       name="products-api"),
    path("api/order/",            views.order_api,          name="order-api"),
    path("api/feedback/",         views.feedback_api,       name="feedback-api"),
    path("vacancy/",              views.vacancy,            name="vacancy"),
    path("api/password-reset/",   views.password_reset_api, name="password-reset-api"),
]
