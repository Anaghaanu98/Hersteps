
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.db.models import Q,Count,F
from django.utils import timezone
from coupon.models import Coupon, CouponUsage
from orders.models import Order
from django.db import transaction


class CouponError(Exception):
    pass

def is_first_order(user):
    has_previous_order = (
        Order.objects.filter(user=user).exclude(order_status="cancelled").filter(
            Q(payment_method="cod") |Q(payment_status="paid")).exists())
    return not has_previous_order

def has_used_percentage_coupon(user, coupon):
    return CouponUsage.objects.filter(
        user=user,
        coupon=coupon,
        status__in=["used", "reserved"]
    ).exists()

def validate_subtotal(subtotal):
    try:
        subtotal = Decimal(str(subtotal))
        if not subtotal.is_finite():
            raise CouponError("Invalid order subtotal.")
        if subtotal <= Decimal("0.00"):
            raise CouponError("Your order subtotal must be greater than zero.")
        if subtotal != subtotal.quantize(Decimal("0.01")):
            raise CouponError("Invalid order subtotal precision.")
    except (InvalidOperation, ValueError, TypeError):
        raise CouponError("Invalid order subtotal.")
    return subtotal

def validate_coupon(user, coupon, subtotal):
    subtotal = validate_subtotal(subtotal)
    today = timezone.localdate()
    
    if coupon.is_deleted:
        raise CouponError("This coupon is no longer available.")
   
    if not coupon.is_active:
        raise CouponError("This coupon is currently disabled.")
    
    if today < coupon.start_date:
        raise CouponError("This coupon is not yet available.")
    
    if today > coupon.end_date:
        raise CouponError("This coupon has expired.")
    
    allocated_count = coupon.usages.filter(
        status__in=["used", "reserved"]
    ).count()
    if allocated_count >= coupon.coupon_usage_limit:
        raise CouponError("This coupon has reached its usage limit.")
    
    if coupon.discount_type == "percentage":
        minimum_amount = max(
            Decimal("4000.00"),
            coupon.minimum_order_amount
        )
        if subtotal < minimum_amount:
            raise CouponError(
                f"Minimum purchase of ₹{minimum_amount:.2f} "
                "is required to apply this coupon."
            )
        if has_used_percentage_coupon(user, coupon):
            raise CouponError(
              "You have already used or reserved this coupon."
            )
    
    elif coupon.discount_type == "fixed":
        if subtotal < coupon.minimum_order_amount:
            raise CouponError(
                f"Minimum purchase of ₹{coupon.minimum_order_amount:.2f} "
                "is required to apply this coupon."
            )
        if not is_first_order(user):
            raise CouponError(
                "This coupon is applicable only to your first order."
            )
        has_reserved_flat_coupon = CouponUsage.objects.filter(
            user=user,
            coupon__discount_type="fixed",
            status="reserved"
        ).exists()
        if has_reserved_flat_coupon:
            raise CouponError(
                "A first-order coupon is already reserved "
                "for another pending order."
            )
    else:
        raise CouponError("Invalid coupon discount type.")
    return coupon

def calculate_discount(coupon, subtotal):
    subtotal = validate_subtotal(subtotal)
    
    if coupon.discount_type == "percentage":
        discount = (subtotal * coupon.discount_value) / Decimal("100")
        if coupon.maximum_discount_amount is not None:
            discount = min(discount,coupon.maximum_discount_amount)
   
    elif coupon.discount_type == "fixed":
        discount = coupon.discount_value
        if coupon.maximum_discount_percentage is not None:
            maximum_allowed_discount = (subtotal * coupon.maximum_discount_percentage) / Decimal("100")
            discount = min(discount,maximum_allowed_discount)
    else:
        raise CouponError("Invalid coupon discount type.")
    
    discount = min(discount, subtotal)
   
    discount = discount.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )
    if discount <= Decimal("0.00"):
        raise CouponError(
            "This coupon does not provide a valid discount for your order."
        )
    return discount

def apply_coupon(user, coupon_code, subtotal):
    coupon_code = (coupon_code or "").strip().upper()
    if not coupon_code:
        raise CouponError("Please enter a coupon code.")
    coupon = Coupon.objects.filter(
        coupon_code__iexact=coupon_code,
        is_deleted=False
    ).first()
    if not coupon:
        raise CouponError("Invalid coupon code.")
    validate_coupon(user, coupon, subtotal)
    discount = calculate_discount(coupon, subtotal)
    return coupon, discount

def get_checkout_coupon(user, coupon_id, subtotal):
    if coupon_id is None:
        return None, Decimal("0.00")
    coupon = Coupon.objects.select_for_update().filter(
        pk=coupon_id,
        is_deleted=False
    ).first()
    if not coupon:
        raise CouponError(
            "The applied coupon is no longer available."
        )
    validate_coupon(
        user=user,
        coupon=coupon,
        subtotal=subtotal
    )
    discount = calculate_discount(
        coupon=coupon,
        subtotal=subtotal
    )
    return coupon, discount


def allocate_coupon_discount(order_items_data, discount):
    subtotal = sum(
        (item["item_total"] for item in order_items_data),
        Decimal("0.00")
    )
    if discount < Decimal("0.00") or discount > subtotal:
        raise CouponError("Invalid coupon discount amount.")
    if discount == Decimal("0.00"):
        for item in order_items_data:
            item["discount_amount"] = Decimal("0.00")
        return order_items_data
    subtotal = validate_subtotal(subtotal)
    subtotal_paise = int(subtotal * 100)
    discount_paise = int(discount * 100)
    allocated_paise = 0
    remainders = []
    for index, item in enumerate(order_items_data):
        item_total_paise = int(item["item_total"] * 100)
        numerator = item_total_paise * discount_paise
        item_discount_paise, remainder = divmod(
            numerator,
            subtotal_paise
        )
        item["discount_amount"] = (
            Decimal(item_discount_paise) / Decimal("100")
        )
        allocated_paise += item_discount_paise
        remainders.append((remainder, index))
    remaining_paise = discount_paise - allocated_paise
    remainders.sort(key=lambda value: (-value[0], value[1]))
    for _, index in remainders[:remaining_paise]:
        order_items_data[index]["discount_amount"] += Decimal("0.01")
    return order_items_data


def record_coupon_usage(coupon, order):
    if coupon is None:
        return None
    if order.discount <= Decimal("0.00"):
        raise CouponError("Invalid order coupon discount.")
    if order.coupon_code != coupon.coupon_code:
        raise CouponError("Order coupon code mismatch.")
    if CouponUsage.objects.filter(order=order).exists():
        raise CouponError(
            "A coupon has already been recorded for this order."
        )
    if order.payment_method == "cod":
        status = "used"
    elif order.payment_method == "wallet":
        if order.payment_status != "paid":
            raise CouponError("Wallet payment is not completed.")
        status = "used"
    elif order.payment_method == "razorpay":
        if order.payment_status != "pending":
            raise CouponError("Invalid Razorpay payment status.")
        status = "reserved"
    else:
        raise CouponError("Invalid payment method.")
    allocated_count = coupon.usages.filter(
        status__in=["used", "reserved"]
    ).count()
    if allocated_count >= coupon.coupon_usage_limit:
        raise CouponError("This coupon has reached its usage limit.")
    return CouponUsage.objects.create(
        coupon=coupon,
        user=order.user,
        order=order,
        discount_amount=order.discount,
        status=status,
        used_at=timezone.now() if status == "used" else None
    )



def confirm_coupon_usage(order):
    if not order.coupon_code:
        return None
    if order.payment_method != "razorpay":
        raise CouponError("Invalid payment method.")
    if order.payment_status != "paid":
        raise CouponError("Order payment is not completed.")
    if order.order_status == "cancelled":
        raise CouponError("This order has been cancelled.")
    usage = CouponUsage.objects.select_for_update().filter(
        order=order
    ).first()
    if not usage:
        raise CouponError("Coupon usage record not found.")
    if usage.status == "used":
        return usage
    if usage.status != "reserved":
        raise CouponError("Invalid coupon usage status.")
    usage.status = "used"
    usage.used_at = timezone.now()
    usage.save(
        update_fields=[
            "status",
            "used_at",
            "updated_at"
        ]
    )
    return usage


def release_coupon_usage(order):
    if not order.coupon_code:
        return None
    if order.order_status != "cancelled":
        raise CouponError(
            "Coupon usage can only be released for a cancelled order."
        )
    usage = CouponUsage.objects.select_for_update().filter(
        order=order
    ).first()
    if not usage:
        raise CouponError("Coupon usage record not found.")
    if usage.status == "released":
        return usage
    if usage.status not in ("used", "reserved"):
        raise CouponError("Invalid coupon usage status.")
    usage.status = "released"
    usage.save(
        update_fields=[
            "status",
            "updated_at"
        ]
    )
    return usage

def get_active_coupons():
    today = timezone.localdate()
    return Coupon.objects.filter(
        is_active=True,
        is_deleted=False,
        start_date__lte=today,
        end_date__gte=today
    ).annotate(
        allocated_count=Count(
            "usages",
            filter=Q(usages__status__in=["used", "reserved"])
        )
    ).filter(
        allocated_count__lt=F("coupon_usage_limit")
    ).order_by("end_date", "coupon_code")

def get_available_coupons(user, subtotal):
    subtotal = validate_subtotal(subtotal)
    coupons = get_active_coupons()
    available_coupons = []
    for coupon in coupons:
        is_eligible = False
        reason = ""
        discount = Decimal("0.00")
        try:
            validate_coupon(user, coupon, subtotal)
            discount = calculate_discount(coupon, subtotal)
            is_eligible = True
        except CouponError as error:
            reason = str(error)
        available_coupons.append({
            "coupon": coupon,
            "is_eligible": is_eligible,
            "reason": reason,
            "discount": discount
        })
    available_coupons.sort(
        key=lambda item: (
            item["is_eligible"],
            item["discount"]
        ),
        reverse=True
    )
    return available_coupons

def get_account_coupons(user):
    available_coupons = []
    used_coupons = CouponUsage.objects.filter(
        user=user,
        status="used"
    ).select_related(
        "coupon", "order"
    ).order_by("-used_at")
    reserved_coupons = CouponUsage.objects.filter(
        user=user,
        status="reserved"
    ).select_related(
        "coupon", "order"
    ).order_by("-created_at")
    unavailable_coupon_ids = set(
        CouponUsage.objects.filter(
            user=user,
            status__in=["used", "reserved"]
        ).values_list("coupon_id", flat=True)
    )
    first_order = is_first_order(user)
    has_reserved_flat_coupon = reserved_coupons.filter(
        coupon__discount_type="fixed"
    ).exists()
    for coupon in get_active_coupons():
        if coupon.pk in unavailable_coupon_ids:
            continue
        if coupon.discount_type == "fixed":
            if not first_order or has_reserved_flat_coupon:
                continue
        elif coupon.discount_type != "percentage":
            continue
        available_coupons.append(coupon)
    return {
        "available_coupons": available_coupons,
        "used_coupons": used_coupons,
        "reserved_coupons": reserved_coupons
    }