from django.urls import path
from . import views

urlpatterns = [
    path("",               views.home,         name="home"),
    path("api/products/",  views.products_api, name="products-api"),
    path("api/order/",     views.order_api,    name="order-api"),
    path("api/feedback/",  views.feedback_api, name="feedback-api"),
]
