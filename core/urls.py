from django.urls import path
from . import views

urlpatterns = [
    path("",                      views.home,               name="home"),
    path("about/",                views.about,              name="about"),
    path("info/",                 views.info,               name="info"),
    path("api/products/",         views.products_api,       name="products-api"),
    path("api/order/",            views.order_api,          name="order-api"),
    path("api/feedback/",         views.feedback_api,       name="feedback-api"),
    path("api/password-reset/",   views.password_reset_api, name="password-reset-api"),
]
