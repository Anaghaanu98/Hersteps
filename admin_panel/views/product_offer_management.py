
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_POST
from admin_panel.decorators import admin_required
from offers.models import ProductOffer
from offers.forms import ProductOfferForm
from offers.admin_services import (
    filter_offers,
    save_offer,
    toggle_offer_status,
    delete_offer
)


@admin_required
def product_offer_list(request):
    offers = ProductOffer.objects.filter(
        is_deleted=False
    ).select_related(
        "product",
        "product__category"
    )

    offers, filters = filter_offers(
        offers,
        request,
        target_field="product"
    )

    paginator = Paginator(offers, 10)
    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    context = {
        "page_obj": page_obj,
        "offer_type": "Product",
        "add_url_name": "admin_panel:add_product_offer",
        "edit_url_name": "admin_panel:edit_product_offer",
        "toggle_url_name": "admin_panel:toggle_product_offer_status",
        "delete_url_name": "admin_panel:delete_product_offer",
        "total_count": paginator.count,
        **filters
    }

    return render(
        request,
        "admin_panel/product_offer_list.html",
        context
    )


@admin_required
def add_product_offer(request):
    if request.method == "POST":
        form = ProductOfferForm(request.POST)

        if form.is_valid():
            try:
                save_offer(
                    form,
                    target_field="product"
                )
            except ValidationError as error:
                form.add_error(
                    None,
                    error.messages
                )
            else:
                messages.success(
                    request,
                    "Product offer created successfully."
                )
                return redirect(
                    "admin_panel:product_offer_list"
                )
    else:
        form = ProductOfferForm()

    context = {
        "form": form,
        "page_title": "Add Product Offer",
        "button_text": "Add Offer",
        "is_edit": False,
        "offer_type": "Product",
        "list_url_name": "admin_panel:product_offer_list",
    }

    return render(
        request,
        "admin_panel/product_offer_form.html",
        context
    )


@admin_required
def edit_product_offer(request, offer_id):
    offer = get_object_or_404(
        ProductOffer,
        pk=offer_id,
        is_deleted=False
    )

    if request.method == "POST":
        form = ProductOfferForm(
            request.POST,
            instance=offer
        )

        if form.is_valid():
            try:
                save_offer(
                    form,
                    target_field="product"
                )
            except ValidationError as error:
                form.add_error(
                    None,
                    error.messages
                )
            else:
                messages.success(
                    request,
                    "Product offer updated successfully."
                )
                return redirect(
                    "admin_panel:product_offer_list"
                )
    else:
        form = ProductOfferForm(instance=offer)

    context = {
        "form": form,
        "offer": offer,
        "page_title": "Edit Product Offer",
        "button_text": "Save Changes",
        "is_edit": True
    }

    return render(
        request,
        "admin_panel/product_offer_form.html",
        context
    )


@admin_required
@require_POST
def toggle_product_offer_status(request, offer_id):
    get_object_or_404(
        ProductOffer,
        pk=offer_id,
        is_deleted=False
    )

    try:
        offer = toggle_offer_status(
            ProductOffer,
            offer_id,
            target_field="product"
        )

        status = "enabled" if offer.is_active else "disabled"

        messages.success(
            request,
            f"Product offer {status} successfully."
        )
    except ValidationError as error:
        messages.error(
            request,
            " ".join(error.messages)
        )
    except ProductOffer.DoesNotExist:
        messages.error(
            request,
            "This offer is no longer available."
        )

    return redirect(
        "admin_panel:product_offer_list"
    )


@admin_required
@require_POST
def delete_product_offer(request, offer_id):
    get_object_or_404(
        ProductOffer,
        pk=offer_id,
        is_deleted=False
    )

    try:
        delete_offer(
            ProductOffer,
            offer_id
        )
        messages.success(
            request,
            "Product offer deleted successfully."
        )
    except ProductOffer.DoesNotExist:
        messages.error(
            request,
            "This offer has already been deleted."
        )

    return redirect(
        "admin_panel:product_offer_list"
    )
