from decimal import Decimal,InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, get_object_or_404, render
from django.views.decorators.http import require_POST

from admin_panel.models import ProductVariant
from cart.models import Cart
from my_accounts.models import Address
from orders.models import Order, OrderItem,OrderStatusHistory,Payment
from wallet.services import debit_wallet, WalletError
from django.contrib.auth import get_user_model
from coupon.services import (
    CouponError,
    get_checkout_coupon,
    allocate_coupon_discount,
    record_coupon_usage
)
from offers.services import get_product_pricing

class OrderValidationError(Exception):
    pass


@login_required(login_url="login")
@require_POST
def place_order(request):

    try:
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(
                    pk=request.user.pk)
            # VALIDATE PAYMENT METHOD

            payment_method = request.POST.get(
                "payment_method",
            )
            
            if payment_method not in ("cod", "wallet","razorpay"):
                raise OrderValidationError(
                    "Please select a valid payment method."
                )
            # Validate delivery address
            address_mode = request.session.get(
                "checkout_address_mode", "saved"
            )

            address_fields = [
                "full_name", "phone", "house_name",
                "locality", "city", "state", "pincode"
            ]

            saved_address = None

            if address_mode == "saved":

                address_id = request.session.get("checkout_address_id")

                
                if not address_id:
                    default_address = (
                        Address.objects.filter(user=request.user)
                        .order_by("-is_default", "-created_at")
                        .first()
                    )

                    if default_address:
                        address_id = default_address.id

                saved_address = Address.objects.filter(
                    id=address_id,
                    user=request.user
                ).first()

                if not saved_address:
                    raise OrderValidationError(
                        "Please select a valid delivery address."
                    )

                delivery_address = {
                    field: getattr(saved_address, field)
                    for field in address_fields
                }

            elif address_mode == "new":

                delivery_address = request.session.get(
                    "checkout_new_address"
                )

                if not delivery_address or any(
                    not delivery_address.get(field)
                    for field in address_fields
                ):
                    raise OrderValidationError(
                        "Please confirm your delivery address."
                    )

            else:
                raise OrderValidationError(
                    "Please select a delivery address."
                )

            # Lock cart rows
            cart_items = list(
                Cart.objects.select_for_update()
                .filter(user=request.user)
                .order_by("pk")
            )

            if not cart_items:
                raise OrderValidationError("Your cart is empty.")

            # Lock product variants
            variant_ids = [item.variant_id for item in cart_items]

            variants = {
                variant.pk: variant
                for variant in ProductVariant.objects
                .select_for_update()
                .select_related("product", "product__category")
                .filter(pk__in=variant_ids)
                .order_by("pk")
            }

            original_subtotal = Decimal("0.00")
            offer_discount = Decimal("0.00")
            subtotal = Decimal("0.00")
            order_items_data = []

            # Validate cart and calculate subtotal
            for item in cart_items:

                variant = variants.get(item.variant_id)

                if not variant:
                    raise OrderValidationError(
                        "One of your cart items is unavailable."
                    )

                product = variant.product

                if not product.is_active or not product.category.is_active:
                    raise OrderValidationError(
                        f"{product.name} is currently unavailable."
                    )

                if variant.stock <= 0:
                    raise OrderValidationError(
                        f"{product.name} - UK {variant.size} is out of stock."
                    )

                if item.quantity < 1 or item.quantity > variant.stock:
                    raise OrderValidationError(
                        f"Insufficient stock for {product.name} - UK {variant.size}."
                    )

                if variant.stock < 10 and item.quantity > 4:
                    raise OrderValidationError(
                        f"Maximum 4 units allowed for {product.name} - UK {variant.size}."
                    )

                # Calculate applicable product/category offer
                pricing = get_product_pricing(product)
                original_price = pricing["original_price"]
                final_price = pricing["final_price"]
                original_item_total = original_price * item.quantity
                item_offer_discount = pricing["discount_amount"] * item.quantity
                item_total = final_price * item.quantity
                # Calculate order-level totals
                original_subtotal += original_item_total
                offer_discount += item_offer_discount
                subtotal += item_total
                # Prepare order item pricing snapshot
                order_items_data.append({
                    "product": product,
                    "variant": variant,
                    "product_name": product.name,
                    "size": variant.size,
                    "quantity": item.quantity,
                    "original_price": original_price,
                    "offer_name": pricing["offer_name"] or "",
                    "offer_type": pricing["offer_type"] or "",
                    "offer_percentage": pricing["discount_percentage"],
                    "offer_discount_amount": item_offer_discount,
                    "price": final_price,
                    "item_total": item_total,
                })

           # Recalculate shipping charge
            shipping_charge = (
                Decimal("0.00")
                if subtotal >= Decimal("2500.00")
                else Decimal("50.00")
            )
            # Retrieve applied coupon from session
            coupon_id = request.session.get("applied_coupon_id")
            # Lock, validate and calculate coupon discount
            coupon, discount = get_checkout_coupon(
                user=request.user,
                coupon_id=coupon_id,
                subtotal=subtotal
            )
            # Allocate discount to individual order items
            allocate_coupon_discount(
                order_items_data=order_items_data,
                discount=discount
            )
            # Calculate final payable amount
            total_amount = subtotal + shipping_charge - discount
            if total_amount <= Decimal("0.00"):
                raise OrderValidationError(
                    "Zero-payable orders are currently not supported. "
                    "Please remove the coupon or modify your cart."
                )
            # Verify the amount displayed to the customer
            try:
                expected_total = Decimal(
                    request.POST.get("expected_total", "")
                )
                if not expected_total.is_finite():
                    raise InvalidOperation
            except (InvalidOperation, TypeError, ValueError):
                raise OrderValidationError(
                    "Invalid checkout amount. Please review your checkout."
                )
            if expected_total != total_amount:
                raise OrderValidationError(
                    "Your order price has changed. "
                    "Please review the updated amount before placing your order."
                )
            # Optionally save new address
            if (
                address_mode == "new"
                and request.session.get("checkout_save_address", False)
            ):
                address_type = request.session.get(
                    "checkout_address_type", "home"
                )

                if address_type not in ("home", "work"):
                    raise OrderValidationError(
                        "Invalid address type."
                    )

                saved_address = Address.objects.create(
                    user=request.user,
                    address_type=address_type,
                    is_default=False,
                    **delivery_address
                )

            # Create order
            order = Order.objects.create(
            user=request.user,
            address=saved_address,
            **delivery_address,
            original_subtotal=original_subtotal,
            offer_discount=offer_discount,
            subtotal=subtotal,
            discount=discount,
            shipping_charge=shipping_charge,
            total_amount=total_amount,
            coupon_code=coupon.coupon_code if coupon else "",
            payment_method=payment_method,
            payment_status="pending",
            order_status="pending",
        )

            OrderStatusHistory.objects.create(
                    order=order,
                    status="pending",
                    changed_by=None
                )

            # Create order items
            OrderItem.objects.bulk_create([
                OrderItem(order=order, **data)
                for data in order_items_data
            ])
            # PROCESS WALLET PAYMENT

            if payment_method == "wallet":

                debit_wallet(
                    user=request.user,
                    amount=total_amount,
                    order=order,
                    description=f"Payment for order {order.order_number}"
                )

                order.payment_status = "paid"

                order.save(
                    update_fields=["payment_status", "updated_at"]
                )
            elif payment_method == "razorpay":
                    Payment.objects.create(
                        order=order,
                        amount=total_amount,
                        status="pending"
                    )
            if coupon:
                record_coupon_usage(
                    coupon=coupon,
                    order=order
                )
            # Deduct stock
            for item in cart_items:
                variant = variants[item.variant_id]
                variant.stock -= item.quantity

            ProductVariant.objects.bulk_update(
                list(variants.values()),
                ["stock"]
            )

            #  Clear cart
            Cart.objects.filter(
                pk__in=[item.pk for item in cart_items],
                user=request.user
            ).delete()

    except (OrderValidationError,WalletError,CouponError) as error:
        messages.error(request, str(error))
        return redirect("orders:checkout")

    # Clear checkout session only after successful transaction
    for key in [
        "checkout_address_id",
        "checkout_address_mode",
        "checkout_new_address",
        "checkout_save_address",
        "checkout_address_type",
        "applied_coupon_id",
    ]:
        request.session.pop(key, None)
    
    if order.payment_method == "razorpay":
        return redirect(
            "orders:razorpay_payment",
            order_uuid=order.order_id
        )
    messages.success(
        request,
        "Your order has been placed successfully!"
    )
    return redirect(
        "orders:order_success",
        order_uuid=order.order_id
    )


@login_required(login_url="login")
def order_success(request, order_uuid):
    order = get_object_or_404(
        Order.objects.prefetch_related("items"),
        order_id=order_uuid,
        user=request.user
    )
    if order.order_status == "cancelled":
        return redirect(
            "orders:order_detail",
            order_uuid=order.order_id
        )
    if (
        order.payment_method in ("razorpay", "wallet")
        and order.payment_status != "paid"
    ):
        messages.error(
            request,
            "Payment has not been completed for this order."
        )
        return redirect(
            "orders:order_detail",
            order_uuid=order.order_id
        )
    return render(
        request,
        "orders/order_success.html",
        {"order": order}
    )