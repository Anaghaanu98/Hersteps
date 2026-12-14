from django.shortcuts import render
from django.utils import timezone
from offers.models import ProductOffer, CategoryOffer
from admin_panel.decorators import admin_required


@admin_required
def offer_dashboard(request):
    today = timezone.localdate()

    product_offers = ProductOffer.objects.filter(
        is_deleted=False
    )
    category_offers = CategoryOffer.objects.filter(
        is_deleted=False
    )

    active_product_offers = product_offers.filter(
        is_active=True,
        start_date__lte=today,
        end_date__gte=today
    ).count()

    active_category_offers = category_offers.filter(
        is_active=True,
        start_date__lte=today,
        end_date__gte=today
    ).count()

    context = {
        "total_product_offers": product_offers.count(),
        "active_product_offers": active_product_offers,
        "total_category_offers": category_offers.count(),
        "active_category_offers": active_category_offers,
        "total_active_offers": (
            active_product_offers + active_category_offers
        )
    }

    return render(
        request,
        "admin_panel/offer_dashboard.html",
        context
    )