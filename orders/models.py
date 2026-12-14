
import uuid
from decimal import Decimal
from django.db import models
from django.conf import settings
from django.db.models import Q,F
from django.core.validators import MinValueValidator


class Order(models.Model):

    ORDER_STATUS = [
        ("pending", "Pending"),
        ("shipped", "Shipped"),
        ("out_for_delivery", "Out for Delivery"),
        ("delivered", "Delivered"),
        ("cancelled", "Cancelled"),
    ]

    PAYMENT_METHODS = [
        ("cod", "Cash on Delivery"),
        ("razorpay", "Razorpay"),
        ("wallet", "Wallet"),
    ]

    PAYMENT_STATUS = [
        ("pending", "Pending"),
        ("paid", "Paid"),
        ("failed", "Failed"),
    ]

    order_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders"
    )

    address = models.ForeignKey(
        "my_accounts.Address",
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    # Delivery address snapshot
    full_name = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)
    house_name = models.CharField(max_length=255)
    locality = models.CharField(max_length=100)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    pincode = models.CharField(max_length=10)

    subtotal = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    discount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    shipping_charge = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    coupon_code = models.CharField(
        max_length=50,
        blank=True
    )

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHODS,
        default="cod"
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS,
        default="pending"
    )

    order_status = models.CharField(
        max_length=20,
        choices=ORDER_STATUS,
        default="pending"
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    

    class Meta:
        ordering = ["-created_at"]
    @property
    def order_number(self):
    
        return f"HERS{self.pk:03d}"
    
    def __str__(self):
        return f"Order {self.order_id}"

class OrderItem(models.Model):

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items"
    )

    product = models.ForeignKey(
        "admin_panel.Product",
        on_delete=models.PROTECT
    )

    variant = models.ForeignKey(
        "admin_panel.ProductVariant",
        on_delete=models.PROTECT
    )

    product_name = models.CharField(max_length=255)

    size = models.CharField(max_length=10)

    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    item_total = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )
    discount_amount = models.DecimalField(
    max_digits=10,
    decimal_places=2,
    default=Decimal("0.00")
)

    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cancelled_order_items"
    )

    ITEM_STATUS = [
        ("active", "Active"),
        ("cancelled", "Cancelled"),
        ("return_requested", "Return Requested"),
        ("returned", "Returned"),
        ]
    
    status = models.CharField(
            max_length=20,
            choices=ITEM_STATUS,
            default="active"
        )
    
    cancellation_reason = models.TextField(
            blank=True
        )
    
    cancelled_at = models.DateTimeField(
            null=True,
            blank=True
        )
    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(discount_amount__gte=0) &
                    Q(discount_amount__lte=F("item_total"))
                ),
                name="order_item_valid_discount_amount"
            ),
    ]
    @property
    def final_amount(self):
        return self.item_total - self.discount_amount
    def __str__(self):
        return f"{self.product_name} - UK {self.size}"
  

class OrderStatusHistory(models.Model):

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="status_history"
    )

    status = models.CharField(
        max_length=20,
        choices=Order.ORDER_STATUS
    )

    changed_at = models.DateTimeField(
        auto_now_add=True
    )

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

class ReturnRequest(models.Model):

    RETURN_STATUS = [
        ("pending", "Pending"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    ]

    order_item = models.OneToOneField(
        OrderItem,
        on_delete=models.PROTECT,
        related_name="return_request"
    )

    reason = models.TextField()

    status = models.CharField(
        max_length=20,
        choices=RETURN_STATUS,
        default="pending"
    )

    requested_at = models.DateTimeField(
        auto_now_add=True
    )

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True
    )
    class Meta:
        ordering = ["-requested_at"]

    def __str__(self):
        return f"Return Request - {self.order_item.product_name}"


class Payment(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]
    payment_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="payments"
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))]
    )
    razorpay_order_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True
    )
    razorpay_payment_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True
    )
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="pending"
    )
    failure_reason = models.CharField(
        max_length=255,
        blank=True
    )
    created_at = models.DateTimeField(
        auto_now_add=True
    )
    updated_at = models.DateTimeField(
        auto_now=True
    )
    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="order_payment_positive_amount"
            ),
            models.UniqueConstraint(
                fields=["order"],
                condition=Q(status="success"),
                name="unique_successful_order_payment"
            )
        ]
    def __str__(self):
        return f"{self.order.order_number} - {self.status}"