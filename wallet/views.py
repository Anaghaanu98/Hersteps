from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils.dateparse import parse_date

from .services import get_or_create_wallet,validate_amount, credit_wallet, WalletError
import logging

from decimal import Decimal
from django.contrib import messages
from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from Hersteps.razorpay_client import get_razorpay_client

from .models import Wallet, WalletRecharge, WalletTransaction
logger = logging.getLogger(__name__)



@login_required(login_url="login")
def wallet_view(request):

    wallet = get_or_create_wallet(request.user)

    recent_transactions = (
        wallet.transactions
        .select_related("order")
        .order_by("-created_at", "-pk")[:5]
    )

    context = {
        "wallet": wallet,
        "recent_transactions": recent_transactions,
    }

    return render(request, "wallet/wallet.html", context)


@login_required(login_url="login")
def transaction_list(request):

    wallet = get_or_create_wallet(request.user)

    transactions = (
        wallet.transactions
        .select_related("order")
        .order_by("-created_at", "-pk")
    )

    # SEARCH BY TRANSACTION ID

    search_query = request.GET.get("q", "").strip()

    if search_query:
        transactions = transactions.filter(
            transaction_id__icontains=search_query
        )

    # DATE FILTER

    from_date = request.GET.get("fromDate", "")
    to_date = request.GET.get("toDate", "")

    if from_date:
        try:
            start_date = parse_date(from_date)
        except ValueError:
            start_date = None

        if start_date:
            transactions = transactions.filter(
                created_at__date__gte=start_date
            )

    if to_date:
        try:
            end_date = parse_date(to_date)
        except ValueError:
            end_date = None

        if end_date:
            transactions = transactions.filter(
                created_at__date__lte=end_date
            )

    context = {
        "wallet": wallet,
        "transactions": transactions,
        "search_query": search_query,
        "from_date": from_date,
        "to_date": to_date,
    }

    return render(
        request,
        "wallet/transaction_list.html",
        context
    )

@login_required(login_url="login")
@require_POST
def create_recharge_order(request):

    try:

        # Get and validate recharge amount

        amount = validate_amount(
            request.POST.get("amount")
        )

        if amount < Decimal("100.00"):
            raise WalletError(
                "Minimum recharge amount is ₹100."
            )

        if amount > Decimal("10000.00"):
            raise WalletError(
                "Maximum recharge amount is ₹10,000."
            )

        # Get user's wallet

        wallet = get_or_create_wallet(request.user)

        # Create pending recharge

        recharge = WalletRecharge.objects.create(
            wallet=wallet,
            amount=amount,
            status="pending"
        )

        # Initialize Razorpay client

        client = get_razorpay_client()

        # Convert rupees into paise

        amount_in_paise = int(amount * 100)

        # Create Razorpay order

        razorpay_order = client.order.create({
            "amount": amount_in_paise,
            "currency": "INR",
            "receipt": str(recharge.recharge_id)
        })

        # Store Razorpay order ID

        recharge.razorpay_order_id = razorpay_order["id"]

        recharge.save(
            update_fields=[
                "razorpay_order_id",
                "updated_at"
            ]
        )

        return JsonResponse({
            "success": True,
            "key": settings.RAZORPAY_KEY_ID,
            "razorpay_order_id": recharge.razorpay_order_id,
            "recharge_id": str(recharge.recharge_id),
            "amount": amount_in_paise,
            "currency": "INR",
            "name": request.user.fullname,
            "email": request.user.email
        })

    except WalletError as e:

        return JsonResponse({
            "success": False,
            "message": str(e)
        }, status=400)

    except Exception:

        logger.exception("Unable to create wallet recharge order")

        return JsonResponse({
            "success": False,
            "message": "Unable to initiate payment. Please try again."
        }, status=502)


@login_required(login_url="login")
@require_POST
def verify_recharge_payment(request):

    razorpay_order_id = request.POST.get(
        "razorpay_order_id"
    )

    razorpay_payment_id = request.POST.get(
        "razorpay_payment_id"
    )

    razorpay_signature = request.POST.get(
        "razorpay_signature"
    )

    # Validate required payment details

    if not all([
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature
    ]):

        return JsonResponse({
            "success": False,
            "message": "Payment details are missing."
        }, status=400)

    try:

        # Fetch recharge belonging to logged-in user

        recharge = WalletRecharge.objects.get(
            razorpay_order_id=razorpay_order_id,
            wallet__user=request.user
        )

        client = get_razorpay_client()

        # Verify Razorpay signature

        client.utility.verify_payment_signature({
            "razorpay_order_id": recharge.razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": razorpay_signature
        })

        # Fetch actual payment details from Razorpay

        payment = client.payment.fetch(
            razorpay_payment_id
        )

        # Validate Razorpay order ID

        if payment["order_id"] != recharge.razorpay_order_id:
            raise WalletError("Payment order mismatch.")

        # Validate payment amount

        expected_amount = int(recharge.amount * 100)

        if payment["amount"] != expected_amount:
            raise WalletError("Payment amount mismatch.")

        # Validate currency

        if payment["currency"] != "INR":
            raise WalletError("Invalid payment currency.")

        # Verify captured payment

        if payment["status"] != "captured":

            return JsonResponse({
                "success": False,
                "message": (
                    "Payment is not yet confirmed. "
                    "Please do not pay again immediately."
                )
            }, status=409)

        # DATABASE TRANSACTION

        with transaction.atomic():

            # Lock wallet first

            wallet = Wallet.objects.select_for_update().get(
                pk=recharge.wallet_id
            )

            # Lock recharge

            recharge = WalletRecharge.objects.select_for_update().get(
                pk=recharge.pk
            )

            # Prevent duplicate wallet credit

            existing_transaction = WalletTransaction.objects.filter(
                recharge=recharge
            ).first()

            if existing_transaction:

                if recharge.razorpay_payment_id != razorpay_payment_id:
                    raise WalletError("Payment reference mismatch.")

                return JsonResponse({
                    "success": True,
                    "message": "Wallet recharge already completed.",
                    "balance": str(wallet.balance)
                })

            # Prevent payment ID reuse

            if WalletRecharge.objects.filter(
                razorpay_payment_id=razorpay_payment_id
            ).exclude(pk=recharge.pk).exists():

                raise WalletError("Payment already processed.")

            # Update recharge details

            recharge.razorpay_payment_id = razorpay_payment_id
            recharge.status = "success"

            recharge.save(
                update_fields=[
                    "razorpay_payment_id",
                    "status",
                    "updated_at"
                ]
            )

            # Credit wallet

            wallet_transaction = credit_wallet(
                user=request.user,
                amount=recharge.amount,
                purpose="recharge",
                recharge=recharge,
                description="Wallet recharge via Razorpay"
            )
        messages.success(
                request,
                f"₹{recharge.amount:.2f} added to your wallet successfully."
            )
        return JsonResponse({
            "success": True,
            "message": "Money added to wallet successfully.",
            "balance": str(wallet_transaction.balance_after),
            "transaction_id": str(
                wallet_transaction.transaction_id
            )
        })

    except WalletRecharge.DoesNotExist:

        return JsonResponse({
            "success": False,
            "message": "Recharge details not found."
        }, status=404)

    except WalletError as e:

        return JsonResponse({
            "success": False,
            "message": str(e)
        }, status=400)

    except Exception:

        logger.exception("Wallet payment verification failed")

        return JsonResponse({
            "success": False,
            "message": (
                "Unable to confirm payment. "
                "Please check your payment status before retrying."
            )
        }, status=502)