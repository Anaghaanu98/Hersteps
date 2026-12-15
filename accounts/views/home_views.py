from django.shortcuts import render, redirect
from django.db.models import Sum, Prefetch,Q,Max,Min,Exists,OuterRef,Value,IntegerField
from decimal import Decimal, InvalidOperation
from admin_panel.models import Product, Category, ProductVariant,Banner
from decimal import Decimal, InvalidOperation
from django.db.models.functions import Coalesce
from django.db.models import Q, Min, Max
from django.shortcuts import render
from offers.services import with_active_offers, attach_product_pricing,annotate_effective_price
from decimal import ROUND_FLOOR, ROUND_CEILING

def home_view(request):
    if request.user.is_authenticated:
        if request.user.is_staff or request.user.is_superuser:
            return redirect("admin_panel:admin_dashboard")

    # Base available products
    available_products = (
        Product.objects.filter(
            is_active=True,
            category__is_active=True
        )
        .annotate(available_stock=Sum("variants__stock"))
        .filter(available_stock__gt=0)
        .select_related("category")
        .prefetch_related(
            "images",
            Prefetch(
                "variants",
                queryset=ProductVariant.objects.filter(stock__gt=0)
            )
        )
    )

    # Latest products
    products = with_active_offers(
        available_products.order_by("-created_at")[:8]
    )
    products = attach_product_pricing(products)

    offer_products = annotate_effective_price(
    available_products
    ).filter(
        best_offer_percentage__gt=0
    ).order_by("-created_at", "pk")[:8]

    offer_products = with_active_offers(offer_products)
    offer_products = attach_product_pricing(offer_products)

    # Active banners
    active_banners = Banner.objects.filter(
        is_active=True
    ).order_by("-created_at", "-pk")[:2]

    context = {
        "products": products,
        "offer_products": offer_products,
        "active_banners": active_banners,
    }
    return render(request, "accounts/home.html", context)
def shop_view(request):
    
   # BASE PRODUCTS
    available_products = Product.objects.filter(
        is_active=True,
        category__is_active=True
    ).filter(
        Exists(
            ProductVariant.objects.filter(
                product_id=OuterRef("pk"),
                stock__gt=0
            )
        )
    )

    available_products = annotate_effective_price(
        available_products
    )

    products = available_products.select_related(
        "category"
    ).prefetch_related(
        "images",
        "variants"
    )
    search_query = request.GET.get("q", "").strip()
    if search_query:
        search_terms = search_query.split()
        for term in search_terms:
            products = products.filter(
                Q(name__icontains=term) |
                Q(description__icontains=term) |
                Q(color__icontains=term) |
                Q(occasion__icontains=term)
            )
    
    # CATEGORY FILTER
    
    categories = Category.objects.filter(is_active=True).order_by("name")

    selected_categories = request.GET.getlist("category")

    if "all" in selected_categories:
        selected_categories = []
    valid_category_ids = list(categories.filter(pk__in=selected_categories).values_list("pk", flat=True))

    selected_categories = [str(category_id) for category_id in valid_category_ids]

    selected_category_name = ""
    if selected_categories:
        products = products.filter(category_id__in=selected_categories)

        if len(selected_categories) == 1:
            selected_category_name = categories.filter(pk=selected_categories[0]).values_list("name",flat=True).first() or ""
     
    # COLOR FILTER
    
    selected_colors = request.GET.getlist("color")
    if selected_colors:
        products = products.filter(color__in=selected_colors)
    
    # SIZE FILTER
    
    selected_sizes = request.GET.getlist("size")
    if selected_sizes:
         products = products.filter(variants__size__in=selected_sizes).distinct()
    
    # OCCASION FILTER
    
    selected_occasions = request.GET.getlist("occasion")
    if selected_occasions:
        products = products.filter(
            occasion__in=selected_occasions
        )

    # OFFERS FILTER
    offers_only = request.GET.get("offers", "") == "yes"

    if offers_only:
     products = products.filter(
            best_offer_percentage__gt=0
    )
    
    # PRICE RANGE
   
    price_limits = available_products.aggregate(
        min_price=Min("effective_price"),
        max_price=Max("effective_price")
)

    min_available_price = price_limits["min_price"]
    max_available_price = price_limits["max_price"]

    if min_available_price is None:
        min_available_price = Decimal("0")

    if max_available_price is None:
        max_available_price = Decimal("10000")

    min_available_price = min_available_price.to_integral_value(
        rounding=ROUND_FLOOR
    )

    max_available_price = max_available_price.to_integral_value(
        rounding=ROUND_CEILING
    )
    def get_valid_price(value, default):
        try:
            price = Decimal(value)
            if not price.is_finite():
                return default
            return max(
                min_available_price,
                min(price, max_available_price)
            )
        except (InvalidOperation, TypeError, ValueError):
            return default
    price_min = request.GET.get("min_price", "").strip()
    price_max = request.GET.get("max_price", "").strip()
    current_min_price = (get_valid_price(price_min, min_available_price)
                          
        if price_min else min_available_price
    )
    current_max_price = (
        get_valid_price(price_max, max_available_price)
        if price_max else max_available_price
    )
    if current_min_price > current_max_price:
        current_min_price, current_max_price = (
            current_max_price,
            current_min_price
        )
    products = products.filter(
        effective_price__gte=current_min_price,
        effective_price__lte=current_max_price
    )
     
    sort_by = request.GET.get("sort", "newest")
    sort_options = {
        "newest": "-created_at",
        "price_low": "effective_price",
        "price_high": "-effective_price",
        "az": "name",
        "za": "-name",
    }
    if sort_by not in sort_options:
        sort_by = "newest"
    products = products.order_by(
        sort_options[sort_by],
        "pk"
    )
    products = with_active_offers(products)
    products = attach_product_pricing(products)
    context = {
        "products": products,
        "categories": categories,
         "selected_categories": selected_categories,
        "selected_category_name": selected_category_name,
         "selected_colors": selected_colors,
        "selected_sizes": selected_sizes,
        "selected_occasions": selected_occasions,
         "search_query": search_query,
        "sort_by": sort_by,
         "color_choices": Product.ColorChoices.choices,
        "occasion_choices": Product.OccasionChoices.choices,
        "size_choices": ProductVariant.SizeChoices.choices,
         "min_available_price": min_available_price,
        "max_available_price": max_available_price,
         "current_min_price": current_min_price,
        "current_max_price": current_max_price,
        "offers_only": offers_only,
    }
    return render(
        request,
        "accounts/product_list.html",
        context
    )
