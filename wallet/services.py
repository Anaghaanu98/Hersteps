from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Wallet, WalletTransaction, WalletRecharge


class WalletError(Exception):
    pass


def get_or_create_wallet(user):

    wallet, created = Wallet.objects.get_or_create(
        user=user
    )

    return wallet


def validate_amount(amount):

    try:
        amount = Decimal(str(amount))

        if not amount.is_finite():
            raise WalletError("Invalid transaction amount.")

        if amount <= 0:
            raise WalletError(
                "Amount must be greater than zero."
            )

        if amount > Decimal("9999999999.99"):
            raise WalletError(
                "Amount exceeds the allowed limit."
            )

        if amount != amount.quantize(Decimal("0.01")):
            raise WalletError(
                "Amount cannot have more than two decimal places."
            )

    except (InvalidOperation, ValueError, TypeError):
        raise WalletError("Invalid transaction amount.")

    return amount


@transaction.atomic
def credit_wallet(
    user,
    amount,
    purpose,
    order=None,
    order_item=None,
    recharge=None,
    description=""
):

    amount = validate_amount(amount)

    allowed_purposes = [
        "recharge",
        "cancellation_refund",
        "return_refund",
    ]

    if purpose not in allowed_purposes:
        raise WalletError("Invalid credit purpose.")

    # Get and lock wallet

    wallet = get_or_create_wallet(user)

    wallet = Wallet.objects.select_for_update().get(
        pk=wallet.pk
    )

    # WALLET RECHARGE

    if purpose == "recharge":

        if recharge is None or order or order_item:
            raise WalletError("Invalid recharge details.")

        recharge = WalletRecharge.objects.select_for_update().get(
            pk=recharge.pk
        )

        if recharge.wallet_id != wallet.pk:
            raise WalletError("Invalid recharge owner.")

        if recharge.amount != amount:
            raise WalletError("Recharge amount mismatch.")

        if WalletTransaction.objects.filter(
            recharge=recharge
        ).exists():
            raise WalletError("Recharge already credited.")

        if (
            recharge.status != "success"
            or not recharge.razorpay_payment_id
        ):
            raise WalletError("Recharge payment not verified.")

        reference = f"recharge_{recharge.recharge_id}"

    # CANCELLATION AND RETURN REFUNDS

    else:

        if not order or not order_item or recharge:
            raise WalletError(
                "Order and order item are required."
            )

        if order.user_id != user.pk:
            raise WalletError("Invalid order owner.")

        if order_item.order_id != order.pk:
            raise WalletError("Invalid order item.")

        if order.payment_status != "paid":
            raise WalletError("Order payment is not completed.")

        expected_status = (
            "cancelled"
            if purpose == "cancellation_refund"
            else "returned"
        )

        if order_item.status != expected_status:
            raise WalletError("Invalid order item status.")

        if WalletTransaction.objects.filter(
            order_item=order_item,
            purpose__in=[
                "cancellation_refund",
                "return_refund"
            ]
        ).exists():
            raise WalletError("Refund already processed.")

        reference = f"refund_{order_item.pk}"

    # Calculate new balance

    balance_after = wallet.balance + amount

    if balance_after > Decimal("9999999999.99"):
        raise WalletError("Wallet balance limit exceeded.")

    # Update wallet balance

    wallet.balance = balance_after

    wallet.save(
        update_fields=["balance", "updated_at"]
    )

    # Create transaction history

    wallet_transaction = WalletTransaction.objects.create(
        wallet=wallet,
        order=order,
        order_item=order_item,
        recharge=recharge,
        transaction_type="credit",
        purpose=purpose,
        amount=amount,
        balance_after=balance_after,
        reference=reference,
        description=description
    )

    return wallet_transaction


@transaction.atomic
def debit_wallet(
    user,
    amount,
    order,
    description=""
):

    amount = validate_amount(amount)

    if order.user_id != user.pk:
        raise WalletError("Invalid order owner.")

    if order.payment_method != "wallet":
        raise WalletError("Invalid payment method.")

    if order.payment_status != "pending":
        raise WalletError("Invalid payment status.")

    if order.total_amount != amount:
        raise WalletError("Order amount mismatch.")

    # Get and lock wallet

    wallet = get_or_create_wallet(user)

    wallet = Wallet.objects.select_for_update().get(
        pk=wallet.pk
    )

    # Prevent duplicate payment

    if WalletTransaction.objects.filter(
        order=order,
        purpose="order_payment"
    ).exists():
        raise WalletError("Order already paid using wallet.")

    # Validate available balance

    if wallet.balance < amount:
        raise WalletError("Insufficient wallet balance.")

    # Calculate new balance

    balance_after = wallet.balance - amount

    wallet.balance = balance_after

    wallet.save(
        update_fields=["balance", "updated_at"]
    )

    # Create transaction history

    wallet_transaction = WalletTransaction.objects.create(
        wallet=wallet,
        order=order,
        transaction_type="debit",
        purpose="order_payment",
        amount=amount,
        balance_after=balance_after,
        reference=f"order_payment_{order.order_id}",
        description=description
    )

    return wallet_transaction