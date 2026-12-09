
import uuid

from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from orders.models import Order
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from orders.services import (cancel_order_items,update_order_status,OrderCancellationError)
from admin_panel.decorators import admin_required
from django.utils.dateparse import parse_date
@admin_required
def order_list(request):

    orders = (
        Order.objects
        .select_related("user")
        .order_by("-created_at", "-pk")
    )

    # Search
    search_query = request.GET.get("q", "").strip()

    if search_query:

        filters = (
            Q(order_id__icontains=search_query)
            |Q(full_name__icontains=search_query)
            | Q(user__email__icontains=search_query)
            | Q(user__username__icontains=search_query)
            | Q(phone__icontains=search_query)
        )

        try:
            order_uuid = uuid.UUID(search_query)
            filters |= Q(order_id=order_uuid)
        except (ValueError, AttributeError):
            pass
        # Search using HerSteps order number
        if search_query.upper().startswith("HERS"):

            number = search_query[4:]

            if number.isdigit():
                filters |= Q(pk=int(number))
        orders = orders.filter(filters)

    # Status filter
    selected_status = request.GET.get("status", "")

    valid_statuses = [
        choice[0] for choice in Order.ORDER_STATUS
    ]

    if selected_status in valid_statuses:
        orders = orders.filter(
            order_status=selected_status
        )
    else:
        selected_status = ""

    # Payment method filter
    selected_payment = request.GET.get("payment", "").strip().lower()

    valid_payment_methods = ["wallet", "razorpay", "cod"]

    if selected_payment in valid_payment_methods:
        orders = orders.filter(
            payment_method=selected_payment
        )
    else:
        selected_payment = ""

    #date filter
    from_date=request.GET.get("fromDate","").strip()
    to_date=request.GET.get("toDate","").strip()

    try:
        start_date= parse_date(from_date) if from_date else None
        end_date=parse_date(to_date) if to_date else None

        if(from_date and not start_date) or (to_date and not end_date):
            messages.error(request,"Please enter valid dates")
        elif start_date and end_date and start_date>end_date:
            messages.error(request,"From date. cannot be greater than to date")
        else:
            if start_date:
                orders=orders.filter(created_at__date__gte=start_date)
            if end_date:
                orders=orders.filter(created_at__date__lte=end_date)

    except ValueError:
        messages.error(request,"Please enter valid dates.")



    # Sorting
    selected_sort = request.GET.get(
            "sort", "newest"
        )

    sort_options = {
        "newest": ("-created_at", "-pk"),
        "oldest": ("created_at", "pk"),
        "amount_high": ("-total_amount", "-pk"),
        "amount_low": ("total_amount", "pk"),
    }

    if selected_sort not in sort_options:
        selected_sort = "newest"

    orders = orders.order_by(
        *sort_options[selected_sort]
    )
    
    query_params = request.GET.copy()
    query_params.pop("page", None)
    query_string = query_params.urlencode()

    # Pagination
    paginator = Paginator(orders, 10)

    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "admin_panel/order_list.html",
        {
            "orders": page_obj,
            "page_obj": page_obj,
            "search_query": search_query,
            "selected_status": selected_status,
            "selected_sort": selected_sort,
            "status_choices": Order.ORDER_STATUS,
            "selected_payment": selected_payment,
            "from_date": from_date,
            "to_date": to_date,
            "query_string": query_string,
        }
    )


@admin_required
def admin_order_detail(request, order_uuid):

    order = get_object_or_404(
        Order.objects
        .select_related("user")
        .prefetch_related(
            "items__product__images",
            "status_history__changed_by",
            "items__cancelled_by",
        ),
        order_id=order_uuid
    )

    status_transitions = {
        "pending": "shipped",
        "shipped": "out_for_delivery",
        "out_for_delivery": "delivered",
    }

    next_status = status_transitions.get(
        order.order_status
    )

    can_cancel = (
        order.order_status == "pending"
        and order.items.filter(
            status="active"
        ).exists()
    )
    has_cancelled_items = order.items.filter(
    status="cancelled"
   ).exists()
    return render(
        request,
        "admin_panel/order_detail.html",
        {
            "order": order,
            "next_status": next_status,
            "can_cancel": can_cancel,
            "status_choices": Order.ORDER_STATUS,
            "has_cancelled_items": has_cancelled_items,
        }
    )


@admin_required
@require_POST
def admin_update_order_status(request, order_uuid):

    order = get_object_or_404(
        Order,
        order_id=order_uuid
    )

    new_status = request.POST.get(
        "order_status", ""
    )

    try:
        update_order_status(
            order_id=order.pk,
            new_status=new_status,
            changed_by=request.user
        )

        messages.success(
            request,
            "Order status updated successfully."
        )

    except OrderCancellationError as error:
        messages.error(request, str(error))

    return redirect(
        "admin_panel:order_detail",
        order_uuid=order_uuid
    )


@admin_required
@require_POST
def admin_cancel_order(request, order_uuid):
    order = get_object_or_404(
        Order,
        order_id=order_uuid
    )
    reason = request.POST.get(
        "cancellation_reason", ""
    ).strip()
    try:
        cancelled_order = cancel_order_items(
            order_id=order.pk,
            reason=reason,
            cancelled_by=request.user
        )
        if cancelled_order.refunded_amount > 0:
            messages.success(
                request,
                f"Order cancelled successfully. "
                f"₹{cancelled_order.refunded_amount:.2f} "
                f"has been credited to the customer's wallet."
            )
        else:
            messages.success(
                request,
                "Order cancelled successfully. "
            )
    except OrderCancellationError as error:
        messages.error(request, str(error))
    return redirect(
        "admin_panel:order_detail",
        order_uuid=order_uuid
    )


@admin_required
@require_POST
def admin_cancel_order_item(request, order_uuid, item_id):
    order = get_object_or_404(
        Order,
        order_id=order_uuid
    )
    reason = request.POST.get(
        "cancellation_reason", ""
    ).strip()
    try:
        cancelled_order = cancel_order_items(
            order_id=order.pk,
            item_id=item_id,
            reason=reason,
            cancelled_by=request.user
        )
        if cancelled_order.refunded_amount > 0:
            messages.success(
                request,
                f"Product cancelled successfully. "
                f"₹{cancelled_order.refunded_amount:.2f} "
                f"has been credited to the customer's wallet."
            )
        else:
            messages.success(
                request,
                "Product cancelled successfully. "
            )
    except OrderCancellationError as error:
        messages.error(request, str(error))
    return redirect(
        "admin_panel:order_detail",
        order_uuid=order_uuid
    )