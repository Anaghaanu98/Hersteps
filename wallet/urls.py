from django.urls import path
from . import views


app_name = "wallet"

urlpatterns = [

    path("",views.wallet_view,name="wallet"),
    path("transactions/",views.transaction_list,name="transaction_list"),
    path(
        "recharge/create/",
        views.create_recharge_order,
        name="create_recharge_order"
    ),

    path(
        "recharge/verify/",
        views.verify_recharge_payment,
        name="verify_recharge_payment"
    ),
]