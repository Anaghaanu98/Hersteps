from decimal import Decimal
from django.db.models import Prefetch
from offers.services import (
    get_active_product_offers,
    get_active_category_offers,
    get_product_pricing
)
def with_cart_offers(queryset):
    return queryset.select_related(
        "variant__product__category"
    ).prefetch_related(
        Prefetch(
            "variant__product__product_offers",
            queryset=get_active_product_offers(),
            to_attr="available_product_offers"
        ),
        Prefetch(
            "variant__product__category__category_offers",
            queryset=get_active_category_offers(),
            to_attr="available_category_offers"
        )
    )
def calculate_cart_pricing(cart_items):
    original_subtotal = Decimal("0.00")
    offer_discount = Decimal("0.00")
    subtotal = Decimal("0.00")
    for item in cart_items:
        product = item.variant.product
        pricing = get_product_pricing(product)
        product.pricing = pricing
        item.original_unit_price = pricing["original_price"]
        item.final_unit_price = pricing["final_price"]
        item.original_item_total = (
            item.original_unit_price * item.quantity
        )
        item.offer_discount = (
            pricing["discount_amount"] * item.quantity
        )
        item.item_total = (
            item.final_unit_price * item.quantity
        )
        original_subtotal += item.original_item_total
        offer_discount += item.offer_discount
        subtotal += item.item_total
    return {
        "original_subtotal": original_subtotal,
        "offer_discount": offer_discount,
        "subtotal": subtotal
    }