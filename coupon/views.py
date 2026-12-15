
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.views.decorators.http import require_POST
from cart.models import Cart
from coupon.services import apply_coupon, CouponError
from cart.services import with_cart_offers, calculate_cart_pricing


def get_cart_subtotal(user):
    cart_items = list(
        with_cart_offers(
            Cart.objects.filter(user=user)
        )
    )
    if not cart_items:
        raise CouponError("Your cart is empty.")
    for item in cart_items:
        variant = item.variant
        product = variant.product
        if not product.is_active or not product.category.is_active:
            raise CouponError(
                f"{product.name} is currently unavailable."
            )
        if variant.stock <= 0:
            raise CouponError(
                f"{product.name} is out of stock."
            )
        if item.quantity < 1 or item.quantity > variant.stock:
            raise CouponError(
                f"Invalid quantity for {product.name}."
            )
        if variant.stock < 10 and item.quantity > 4:
            raise CouponError(
                f"Maximum 4 units allowed for {product.name}."
            )
    pricing = calculate_cart_pricing(cart_items)
    return pricing["subtotal"]

@login_required(login_url="login")
@require_POST
def apply_coupon_view(request):
    
    if request.session.get("applied_coupon_id"):
        messages.error(
            request,
            "Remove the existing coupon before applying another coupon."
        )
        return redirect("orders:checkout")
    coupon_code = request.POST.get("coupon_code", "").strip()
    try:
        subtotal = get_cart_subtotal(request.user)
        coupon, discount = apply_coupon(user=request.user,coupon_code=coupon_code,subtotal=subtotal
        )
    except CouponError as error:
        messages.error(request, str(error))
        return redirect("orders:checkout")
    
    request.session["applied_coupon_id"] = coupon.pk
    messages.success(
        request,
        f"Coupon {coupon.coupon_code} applied successfully! "
        f"You saved ₹{discount:.2f}."
    )
    return redirect("orders:checkout")

@login_required(login_url="login")
@require_POST
def remove_coupon_view(request):
    coupon_id = request.session.pop("applied_coupon_id", None)
    if coupon_id is None:
        messages.error(request, "No coupon is currently applied.")
    else:
        messages.success(request, "Coupon removed successfully.")
    return redirect("orders:checkout")

