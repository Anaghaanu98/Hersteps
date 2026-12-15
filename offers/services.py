
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Prefetch
from django.utils import timezone
from .models import ProductOffer, CategoryOffer
from django.db.models import (
    OuterRef, Subquery, DecimalField,
    Value, F, ExpressionWrapper
)
from django.db.models.functions import Coalesce, Greatest, Round



def get_active_product_offers():
    today = timezone.localdate()
    return ProductOffer.objects.filter(
        is_active=True,
        is_deleted=False,
        start_date__lte=today,
        end_date__gte=today,
        product__is_active=True,
        product__category__is_active=True
    ).order_by("-discount_percentage", "pk")


def get_active_category_offers():
    today = timezone.localdate()
    return CategoryOffer.objects.filter(
        is_active=True,
        is_deleted=False,
        start_date__lte=today,
        end_date__gte=today,
        category__is_active=True
    ).order_by("-discount_percentage", "pk")


def with_active_offers(queryset):
    return queryset.select_related(
        "category"
    ).prefetch_related(
        Prefetch(
            "product_offers",
            queryset=get_active_product_offers(),
            to_attr="available_product_offers"
        ),
        Prefetch(
            "category__category_offers",
            queryset=get_active_category_offers(),
            to_attr="available_category_offers"
        )
    )


def get_best_offer(product):
    if not product.is_active or not product.category.is_active:
        return None, None

    if hasattr(product, "available_product_offers"):
        product_offer = next(
            iter(product.available_product_offers),
            None
        )
    else:
        product_offer = get_active_product_offers().filter(
            product=product
        ).first()

    if hasattr(product.category, "available_category_offers"):
        category_offer = next(
            iter(product.category.available_category_offers),
            None
        )
    else:
        category_offer = get_active_category_offers().filter(
            category=product.category
        ).first()

    if product_offer and category_offer:
        if product_offer.discount_percentage >= category_offer.discount_percentage:
            return product_offer, "product"
        return category_offer, "category"

    if product_offer:
        return product_offer, "product"

    if category_offer:
        return category_offer, "category"

    return None, None


def get_product_pricing(product):
    original_price = product.price
    offer, offer_type = get_best_offer(product)

    discount_percentage = Decimal("0.00")
    discount_amount = Decimal("0.00")
    final_price = original_price

    if offer:
        discount_percentage = offer.discount_percentage
        discount_amount = (
            original_price * discount_percentage / Decimal("100")
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
        final_price = original_price - discount_amount

    return {
        "original_price": original_price,
        "final_price": final_price,
        "discount_percentage": discount_percentage,
        "discount_amount": discount_amount,
        "has_offer": offer is not None,
        "offer_type": offer_type,
        "offer_name": offer.offer_name if offer else None,
        "offer_id": offer.pk if offer else None
    }

def attach_product_pricing(products):
    for product in products:
        product.pricing = get_product_pricing(product)
    return products

def annotate_effective_price(queryset):
    percentage_field = DecimalField(
        max_digits=5,
        decimal_places=2
    )
    money_field = DecimalField(
        max_digits=12,
        decimal_places=2
    )

    product_offer = get_active_product_offers().filter(
        product_id=OuterRef("pk")
    ).values("discount_percentage")[:1]

    category_offer = get_active_category_offers().filter(
        category_id=OuterRef("category_id")
    ).values("discount_percentage")[:1]

    return queryset.annotate(
        product_offer_percentage=Coalesce(
            Subquery(
                product_offer,
                output_field=percentage_field
            ),
            Value(Decimal("0.00")),
            output_field=percentage_field
        ),
        category_offer_percentage=Coalesce(
            Subquery(
                category_offer,
                output_field=percentage_field
            ),
            Value(Decimal("0.00")),
            output_field=percentage_field
        )
    ).annotate(
        best_offer_percentage=Greatest(
            F("product_offer_percentage"),
            F("category_offer_percentage")
        )
    ).annotate(
        offer_discount_amount=Round(
            ExpressionWrapper(
                F("price") * F("best_offer_percentage")
                / Value(Decimal("100")),
                output_field=money_field
            ),
            precision=2
        )
    ).annotate(
        effective_price=ExpressionWrapper(
            F("price") - F("offer_discount_amount"),
            output_field=money_field
        )
    )