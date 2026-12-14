from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Count, Q, F
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
from coupon.models import Coupon
from coupon.forms import CouponForm
from admin_panel.decorators import admin_required


@admin_required
def coupon_list(request):
    today=timezone.localdate()
    coupons= Coupon.objects.filter(is_deleted=False).annotate(
        confirmed_count=Count("usages",filter=Q(usages__status="used")),
        allocated_count=Count("usages",filter=Q(usages__status__in=["used","reserved"]))).order_by(
            "-created_at","pk")
    total_coupons=coupons.count()

    search_query=request.GET.get("q","").strip()
    if search_query:
        coupons=coupons.filter(coupon_code__icontains=search_query)

    status_filter=request.GET.get("status","")
    if status_filter=="active":
        coupons=coupons.filter(is_active=True,start_date__lte=today,end_date__gte=today,
                               allocated_count__lt=F("coupon_usage_limit"))
    elif status_filter=="disabled":
        coupons=coupons.filter(is_active=False,end_date__gte=today)
    elif status_filter=="expired":
        coupons=coupons.filter(end_date__lte=today)
    elif status_filter=="upcoming":
        coupons=coupons.filter(is_active=True,start_date__gt=today,end_date__gte=today)
    elif status_filter=="exhausted":
        coupons=coupons.filter(is_active=True,start_date__lte=today,
                               end_date__gte=today,allocated_count__gte=F("coupon_usage_limit"))


    discount_type=request.GET.get("discount_type","")
    if discount_type in ("percentage","fixed"):
        coupons=coupons.filter(discount_type=discount_type)

    paginator=Paginator(coupons,10)
    page_number=request.GET.get("page")
    page_obj=paginator.get_page(page_number)

    for coupon in page_obj.object_list:
        if coupon.end_date < today:
            coupon.display_status = "Expired"
        elif not coupon.is_active:
            coupon.display_status = "Disabled"
        elif coupon.start_date > today:
            coupon.display_status = "Upcoming"
        elif coupon.allocated_count >= coupon.coupon_usage_limit:
            coupon.display_status = "Exhausted"
        else:
            coupon.display_status = "Active"
    context = {
        "page_obj": page_obj,
        "total_coupons": total_coupons,
        "search_query": search_query,
        "status_filter": status_filter,
        "discount_type": discount_type,
        "today": today
    }
    return render(
        request,
        "admin_panel/coupon_list.html",
        context
    )



@admin_required
def add_coupon(request):
    if request.method == "POST":
        form=CouponForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    coupon=form.save()
            except IntegrityError as error:
                print("COUPON INTEGRITY ERROR:", str(error))
                form.add_error(None,"Unable to create coupon. Please check the coupon details.")
            else:
                messages.success(request,f"Coupon{coupon.coupon_code} created successfully")
                return redirect("admin_panel:coupon_list")

    else:
        form=CouponForm()

    context={"form":form,"is_edit":False,"page_title":"Add Coupon"}
    return render(request,"admin_panel/coupon_form.html",context)


@admin_required
def edit_coupon(request,coupon_id):
    if request.method == "POST":
        try:
            with transaction.atomic():
                coupon = get_object_or_404(
                    Coupon.objects.select_for_update(),
                    pk=coupon_id,
                    is_deleted=False
                )
                form = CouponForm(
                    request.POST,
                    instance=coupon
                )
                if form.is_valid():
                    coupon = form.save()
                    messages.success(
                        request,
                        f"Coupon {coupon.coupon_code} updated successfully."
                    )
                    return redirect("admin_panel:coupon_list")
        except IntegrityError:
            form.add_error(
                None,
                "Unable to update coupon. Please check the coupon details."
            )
    else:
        coupon = get_object_or_404(
            Coupon,
            pk=coupon_id,
            is_deleted=False
        )
        form = CouponForm(instance=coupon)
    context = {
        "form": form,
        "coupon": coupon,
        "is_edit": True,
        "page_title": "Edit Coupon"
    }
    return render(
        request,
        "admin_panel/coupon_form.html",
        context
    )


@admin_required
@require_POST
def toggle_coupon_status(request, coupon_id):
    with transaction.atomic():
        coupon = get_object_or_404(
            Coupon.objects.select_for_update(),
            pk=coupon_id,
            is_deleted=False
        )
        today = timezone.localdate()
        if coupon.end_date < today:
            messages.error(
                request,
                "Expired coupons cannot be enabled or disabled."
            )
            return redirect("admin_panel:coupon_list")
        coupon.is_active = not coupon.is_active
        coupon.save(
            update_fields=["is_active", "updated_at"]
        )
        if coupon.is_active:
            messages.success(
                request,
                f"Coupon {coupon.coupon_code} enabled successfully."
            )
        else:
            messages.success(
                request,
                f"Coupon {coupon.coupon_code} disabled successfully."
            )
    return redirect("admin_panel:coupon_list")

@admin_required
@require_POST
def delete_coupon(request, coupon_id):
    with transaction.atomic():
        coupon = get_object_or_404(
            Coupon.objects.select_for_update(),
            pk=coupon_id,
            is_deleted=False
        )
        coupon_code = coupon.coupon_code
        if coupon.usages.exists():
            coupon.is_deleted = True
            coupon.is_active = False
            coupon.save(
                update_fields=[
                    "is_deleted",
                    "is_active",
                    "updated_at"
                ]
            )
        else:
            coupon.delete()
        messages.success(
            request,
            f"Coupon {coupon_code} deleted successfully."
        )
    return redirect("admin_panel:coupon_list")
   
    

