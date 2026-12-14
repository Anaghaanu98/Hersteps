import logging
import razorpay
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from orders.models import Order, Payment
from django.http import JsonResponse
from coupon.services import confirm_coupon_usage, CouponError
logger = logging.getLogger(__name__)

client = razorpay.Client(
    auth=(
        settings.RAZORPAY_KEY_ID,
        settings.RAZORPAY_KEY_SECRET
    )
)

@login_required(login_url="login")
def razorpay_payment(request, order_uuid):
    order = get_object_or_404(
        Order,
        order_id=order_uuid,
        user=request.user,
        payment_method="razorpay"
    )
    if order.order_status == "cancelled":
        messages.error(request, "This order has been cancelled.")
        return redirect(
            "orders:order_detail",
            order_uuid=order.order_id
        )
    if order.payment_status == "paid":
        return redirect(
            "orders:order_success",
            order_uuid=order.order_id
        )
    payment = order.payments.order_by("-created_at").first()
    if not payment:
        messages.error(request, "Payment record not found.")
        return redirect(
            "orders:order_detail",
            order_uuid=order.order_id
        )
    return render(
        request,
        "orders/razorpay_payment.html",
        {
            "order": order,
            "payment": payment,
        }
    )

@login_required(login_url="login")
@require_POST
def verify_razorpay_payment(request, order_uuid):
    razorpay_order_id = request.POST.get("razorpay_order_id")
    razorpay_payment_id = request.POST.get("razorpay_payment_id")
    razorpay_signature = request.POST.get("razorpay_signature")
    if not all([
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature
    ]):
        messages.error(request, "Incomplete payment details.")
        return redirect(
            "orders:razorpay_payment",
            order_uuid=order_uuid
        )
    try:
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                order_id=order_uuid,
                user=request.user,
                payment_method="razorpay"
            )
            payment = get_object_or_404(
                Payment.objects.select_for_update(),
                order=order,
                razorpay_order_id=razorpay_order_id
            )
            # Verify Razorpay signature
            client.utility.verify_payment_signature({
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature
            })
            # Prevent repeated payment processing
            if order.payment_status == "paid":
                if (
                    payment.status == "success"
                    and payment.razorpay_payment_id == razorpay_payment_id
                ):
                    return redirect(
                        "orders:order_success",
                        order_uuid=order.order_id
                    )
                messages.error(
                    request,
                    "Another payment has already been recorded for this order."
                )
                return redirect(
                    "orders:order_detail",
                    order_uuid=order.order_id
                )
            # Fetch actual payment details from Razorpay
            razorpay_payment = client.payment.fetch(
                razorpay_payment_id
            )
            if (
                razorpay_payment["order_id"] != payment.razorpay_order_id
                or razorpay_payment["amount"] != int(payment.amount * 100)
                or razorpay_payment["currency"] != "INR"
                or payment.amount != order.total_amount
            ):
                messages.error(request, "Payment details do not match.")
                return redirect(
                    "orders:razorpay_payment",
                    order_uuid=order.order_id
                )
            if razorpay_payment["status"] != "captured":
                messages.warning(
                    request,
                    "Payment confirmation is pending. Please do not pay again."
                )
                return redirect(
                    "orders:razorpay_payment",
                    order_uuid=order.order_id
                )
            if order.order_status != "pending":
                logger.error(
                    "Captured payment for unavailable order %s",
                    order.order_id
                )
                messages.error(
                    request,
                    "Your payment requires reconciliation. Please contact support."
                )
                return redirect(
                    "orders:order_detail",
                    order_uuid=order.order_id
                )
            # Update Payment record
            payment.razorpay_payment_id = razorpay_payment_id
            payment.status = "success"
            payment.failure_reason = ""
            payment.save(
                update_fields=[
                    "razorpay_payment_id",
                    "status",
                    "failure_reason",
                    "updated_at"
                ]
            )
            # Update Order payment status
            order.payment_status = "paid"
            order.save(
                update_fields=[
                    "payment_status",
                    "updated_at"
                ]
            )
            # Confirm reserved coupon usage
            confirm_coupon_usage(order)
    except CouponError:
        logger.exception("Coupon confirmation failed for order %s", order_uuid)
        messages.warning(
            request,
            "Payment confirmation requires verification. "
            "Please check your payment status before paying again."
        )
        return redirect(
            "orders:payment_failure",
            order_uuid=order_uuid
        )
    except razorpay.errors.SignatureVerificationError:
        messages.error(
            request,
            "Payment signature verification failed."
        )
        return redirect(
            "orders:razorpay_payment",
            order_uuid=order_uuid
        )
    except (
        razorpay.errors.BadRequestError,
        razorpay.errors.ServerError,
        razorpay.errors.GatewayError
    ):
        logger.exception("Razorpay payment verification failed")
        messages.warning(
            request,
            "Unable to confirm payment. Please do not make another payment until the status is verified."
        )
        return redirect(
            "orders:razorpay_payment",
            order_uuid=order_uuid
        )
    messages.success(
        request,
        "Payment successful. Your order has been placed successfully!"
    )
    return redirect(
        "orders:order_success",
        order_uuid=order_uuid
    )

@login_required(login_url="login")
@require_POST
def create_razorpay_order(request, order_uuid):
    try:
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                order_id=order_uuid,
                user=request.user,
                payment_method="razorpay"
            )
            if order.order_status != "pending":
                return JsonResponse({
                    "success": False,
                    "message": "Order is unavailable for payment."
                }, status=400)
            if order.payment_status == "paid":
                return JsonResponse({
                    "success": True,
                    "already_paid": True
                })
            payment = (
                order.payments.select_for_update()
                .order_by("-created_at")
                .first()
            )
            if not payment or payment.amount != order.total_amount:
                return JsonResponse({
                    "success": False,
                    "message": "Invalid payment details."
                }, status=400)
            amount_in_paise = int(payment.amount * 100)
            # CREATE OR REUSE RAZORPAY ORDER
            if not payment.razorpay_order_id:
                razorpay_order = client.order.create({
                    "amount": amount_in_paise,
                    "currency": "INR",
                    "receipt": str(payment.payment_id),
                    "partial_payment": False
                })
                payment.razorpay_order_id = razorpay_order["id"]
                payment.save(
                    update_fields=[
                        "razorpay_order_id",
                        "updated_at"
                    ]
                )
            else:
                result = reconcile_payment(order, payment)
                if result == "paid":
                    return JsonResponse({
                        "success": True,
                        "already_paid": True
                    })
                if result not in ("failed", "not_started"):
                    return JsonResponse({
                        "success": False,
                        "message": (
                            "Your previous payment is awaiting "
                            "confirmation. Please do not pay again."
                        )
                    }, status=409)
            # RESET STATUS FOR A NEW ATTEMPT
            payment.status = "pending"
            payment.failure_reason = ""
            payment.save(
                update_fields=[
                    "status",
                    "failure_reason",
                    "updated_at"
                ]
            )
            order.payment_status = "pending"
            order.save(
                update_fields=[
                    "payment_status",
                    "updated_at"
                ]
            )
            return JsonResponse({
                "success": True,
                "already_paid": False,
                "key": settings.RAZORPAY_KEY_ID,
                "razorpay_order_id": payment.razorpay_order_id,
                "amount": amount_in_paise,
                "currency": "INR",
                "order_number": order.order_number,
                "name": order.full_name,
                "email": request.user.email,
                "phone": order.phone
            })
    except (CouponError,
        razorpay.errors.BadRequestError,
        razorpay.errors.ServerError,
        razorpay.errors.GatewayError
    ):
        logger.exception("Razorpay payment initialisation failed")
        return JsonResponse({
            "success": False,
            "message": (
                "Unable to confirm payment status. "
                "Please check before retrying."
            )
        }, status=502)

    
@login_required(login_url="login")
def payment_failure(request, order_uuid):
    order = get_object_or_404(
        Order,
        order_id=order_uuid,
        user=request.user,
        payment_method="razorpay"
    )
    if order.order_status == "cancelled":
        return redirect(
            "orders:order_detail",
            order_uuid=order.order_id
        )
    if order.payment_status == "paid":
        return redirect(
            "orders:order_success",
            order_uuid=order.order_id
        )
    return render(
        request,
        "orders/payment_failure.html",
        {"order": order}
    )

def reconcile_payment(order, payment):
    if not payment.razorpay_order_id:
        return "not_started"
    gateway_order = client.order.fetch(
        payment.razorpay_order_id
    )
    if (
        gateway_order["amount"] != int(payment.amount * 100)
        or gateway_order["currency"] != "INR"
        or payment.amount != order.total_amount
    ):
        return "unconfirmed"
    response = client.order.payments(
        payment.razorpay_order_id
    )
    attempts = response.get("items", [])
    # Avoid making a retry decision using incomplete results
    if len(attempts) != gateway_order.get("attempts"):
        return "unconfirmed"    
    captured_payments = [
        attempt for attempt in attempts
        if attempt["status"] == "captured"
    ]
    # SUCCESSFUL PAYMENT
    if captured_payments:
        if len(captured_payments) != 1:
            return "unconfirmed"
        captured = captured_payments[0]
        if (
            captured["order_id"] != payment.razorpay_order_id
            or captured["amount"] != int(payment.amount * 100)
            or captured["currency"] != "INR"
            or captured.get("amount_refunded", 0) != 0
            or order.order_status != "pending"
        ):
            return "unconfirmed"
        payment.razorpay_payment_id = captured["id"]
        payment.status = "success"
        payment.failure_reason = ""
        payment.save(
            update_fields=[
                "razorpay_payment_id",
                "status",
                "failure_reason",
                "updated_at"
            ]
        )
        order.payment_status = "paid"
        order.save(
            update_fields=[
                "payment_status",
                "updated_at"
            ]
        )
        confirm_coupon_usage(order)
        return "paid"
    # PAYMENT STILL IN PROGRESS
    if any(
        attempt["status"] in ("created", "authorized")
        for attempt in attempts
    ):
        return "unconfirmed"
    # CONFIRMED FAILED ATTEMPTS
    if (
        attempts
        and all(
            attempt["status"] == "failed"
            for attempt in attempts
        )
        and gateway_order["status"] == "attempted"
    ):
        latest_attempt = max(
            attempts,
            key=lambda attempt: attempt["created_at"]
        )
        payment.status = "failed"
        payment.failure_reason = (
            latest_attempt.get("error_description")
            or "Payment failed."
        )[:255]
        payment.save(
            update_fields=[
                "status",
                "failure_reason",
                "updated_at"
            ]
        )
        order.payment_status = "failed"
        order.save(
            update_fields=[
                "payment_status",
                "updated_at"
            ]
        )
        return "failed"
    # NO PAYMENT ATTEMPT
    if not attempts and gateway_order["status"] == "created":
        return "not_started"
    return "unconfirmed"


@login_required(login_url="login")
@require_POST
def check_payment_status(request, order_uuid):
    try:
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                order_id=order_uuid,
                user=request.user,
                payment_method="razorpay"
            )
            if order.order_status == "cancelled":
                return redirect(
                    "orders:order_detail",
                    order_uuid=order.order_id
                )
            if order.payment_status == "paid":
                return redirect(
                    "orders:order_success",
                    order_uuid=order.order_id
                )
            payment = (
                order.payments.select_for_update()
                .order_by("-created_at")
                .first()
            )
            if not payment:
                messages.error(request, "Payment record not found.")
                return redirect(
                    "orders:order_detail",
                    order_uuid=order.order_id
                )
            result = reconcile_payment(order, payment)
        if result == "paid":
            messages.success(
                request,
                "Payment successful. Your order has been confirmed!"
            )
            return redirect(
                "orders:order_success",
                order_uuid=order.order_id
            )
        elif result == "failed":
            messages.error(
                request,
                "Your previous payment failed. You can retry payment."
            )
        elif result == "not_started":
            messages.info(
                request,
                "Payment has not been completed. You can proceed with payment."
            )
        else:
            messages.warning(
                request,
                "Payment confirmation is pending. Please do not pay again."
            )
    except (CouponError,
        razorpay.errors.BadRequestError,
        razorpay.errors.ServerError,
        razorpay.errors.GatewayError
    ):
        logger.exception("Payment status check failed")
        messages.error(
            request,
            "Unable to check payment status. Please try again later."
        )
    return redirect(
        "orders:payment_failure",
        order_uuid=order_uuid
    )