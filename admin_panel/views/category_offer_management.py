
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_POST
from admin_panel.decorators import admin_required
from offers.models import CategoryOffer
from offers.forms import CategoryOfferForm
from offers.admin_services import (
    filter_offers,
    save_offer,
    toggle_offer_status,
    delete_offer
)


@admin_required
def category_offer_list(request):
    offers = CategoryOffer.objects.filter(
        is_deleted=False
    ).select_related("category")

    offers, filters = filter_offers(
        offers,
        request,
        target_field="category"
    )

    paginator = Paginator(offers, 10)
    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    context = {
        "page_obj": page_obj,
        "offer_type": "Category",
        "add_url_name": "admin_panel:add_category_offer",
        "edit_url_name": "admin_panel:edit_category_offer",
        "toggle_url_name": "admin_panel:toggle_category_offer_status",
        "delete_url_name": "admin_panel:delete_category_offer",
        "total_count": paginator.count,
        **filters
    }

    return render(
        request,
        "admin_panel/category_offer_list.html",
        context
    )


@admin_required
def add_category_offer(request):
    if request.method == "POST":
        form = CategoryOfferForm(request.POST)

        if form.is_valid():
            try:
                save_offer(
                    form,
                    target_field="category"
                )
            except ValidationError as error:
                form.add_error(
                    None,
                    error.messages
                )
            else:
                messages.success(
                    request,
                    "Category offer created successfully."
                )
                return redirect(
                    "admin_panel:category_offer_list"
                )
    else:
        form = CategoryOfferForm()

    context = {
        "form": form,
        "page_title": "Add Category Offer",
        "button_text": "Add Offer",
        "is_edit": False,
        "offer_type": "Category",
        "list_url_name": "admin_panel:category_offer_list",
    }

    return render(
        request,
        "admin_panel/category_offer_form.html",
        context
    )


@admin_required
def edit_category_offer(request, offer_id):
    offer = get_object_or_404(
        CategoryOffer,
        pk=offer_id,
        is_deleted=False
    )

    if request.method == "POST":
        form = CategoryOfferForm(
            request.POST,
            instance=offer
        )

        if form.is_valid():
            try:
                save_offer(
                    form,
                    target_field="category"
                )
            except ValidationError as error:
                form.add_error(
                    None,
                    error.messages
                )
            else:
                messages.success(
                    request,
                    "Category offer updated successfully."
                )
                return redirect(
                    "admin_panel:category_offer_list"
                )
    else:
        form = CategoryOfferForm(instance=offer)

    context = {
        "form": form,
        "offer": offer,
        "page_title": "Edit Category Offer",
        "button_text": "Save Changes",
        "is_edit": True
    }

    return render(
        request,
        "admin_panel/category_offer_form.html",
        context
    )


@admin_required
@require_POST
def toggle_category_offer_status(request, offer_id):
    get_object_or_404(
        CategoryOffer,
        pk=offer_id,
        is_deleted=False
    )

    try:
        offer = toggle_offer_status(
            CategoryOffer,
            offer_id,
            target_field="category"
        )

        status = "enabled" if offer.is_active else "disabled"

        messages.success(
            request,
            f"Category offer {status} successfully."
        )
    except ValidationError as error:
        messages.error(
            request,
            " ".join(error.messages)
        )
    except CategoryOffer.DoesNotExist:
        messages.error(
            request,
            "This offer is no longer available."
        )

    return redirect(
        "admin_panel:category_offer_list"
    )


@admin_required
@require_POST
def delete_category_offer(request, offer_id):
    get_object_or_404(
        CategoryOffer,
        pk=offer_id,
        is_deleted=False
    )

    try:
        delete_offer(
            CategoryOffer,
            offer_id
        )
        messages.success(
            request,
            "Category offer deleted successfully."
        )
    except CategoryOffer.DoesNotExist:
        messages.error(
            request,
            "This offer has already been deleted."
        )

    return redirect(
        "admin_panel:category_offer_list"
    )
