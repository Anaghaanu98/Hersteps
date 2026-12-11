from decimal import Decimal
from django.db import models
from django.core.validators import RegexValidator,MinValueValidator,MaxValueValidator
from django.db.models.functions import Upper
from django.db.models import Q, F
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.conf import settings

class Coupon(models.Model):
    DISCOUNT_TYPE_CHOICES=[
        ("percentage","Percentage"),("fixed","Flat Amount"),
    ]

    coupon_code=models.CharField(max_length=30,unique=True,
                validators=[RegexValidator(regex=r"^[A-Z0-9_-]+$",
                                           message="Coupon code can contain only letters, numbers, hyphens and underscores.")])
    discount_type= models.CharField(max_length=15,choices=DISCOUNT_TYPE_CHOICES)
    discount_value=models.DecimalField(max_digits=12,decimal_places=2,validators=[MinValueValidator(Decimal("0.01")) ])
    minimum_order_amount=models.DecimalField(max_digits=12,decimal_places=2,default=Decimal("4000.00"),
                                             validators=[MinValueValidator(Decimal("1.00"))])
    maximum_discount_amount=models.DecimalField(max_digits=12,decimal_places=2,null=True,blank=True,
                                                validators=[MinValueValidator(Decimal("0.01"))])
    maximum_discount_percentage=models.DecimalField(max_digits=5,decimal_places=2,null=True,blank=True,
                                                    validators=[MinValueValidator(Decimal("0.01")),MaxValueValidator(Decimal("100.00"))])

    coupon_usage_limit=models.PositiveIntegerField(validators=[MinValueValidator(1)])
    start_date=models.DateField()
    end_date=models.DateField()
    is_active=models.BooleanField(default=True)
    is_deleted=models.BooleanField(default=False)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)

    class Meta:
        ordering=["-created_at"]
        constraints=[models.UniqueConstraint(Upper("coupon_code"),
                                             name="unique_coupon_code_case_insensitive"),
                     models.CheckConstraint(condition=(Q(discount_type="percentage", minimum_order_amount__gte=Decimal("4000.00"))|
                                                        Q(discount_type="fixed",minimum_order_amount=Decimal("0.00"))),
                                            name="coupon_minimum_order_by_type"),
                     models.CheckConstraint(condition=Q(discount_value__gt=0),
                                            name="coupon_positive_discount"),
                     models.CheckConstraint(condition=(Q(discount_type="fixed")| Q(discount_type="percentage",discount_value__lte=100)),
                                            name="coupon_valid_discount_type_value"),
                     models.CheckConstraint(condition=Q(end_date__gte=F("start_date")),
                                            name="coupon_valid_date_range"),
                     models.CheckConstraint(condition=Q(coupon_usage_limit__gt=0),
                                            name="coupon_positive_usage_limit"),
                     models.CheckConstraint(condition=(Q(maximum_discount_amount__isnull=True) | Q(maximum_discount_amount__gt=0)),
                                            name="coupon_valid_maximum_amount"),
                     models.CheckConstraint(condition=(Q(maximum_discount_percentage__isnull=True) |
                                                       Q(maximum_discount_percentage__gt=0, maximum_discount_percentage__lte=100)),
                                            name="coupon_valid_maximum_percentage"),
                     models.CheckConstraint(condition=(Q(discount_type="percentage",maximum_discount_percentage__isnull=True)|
                                                       Q(discount_type="fixed",maximum_discount_amount__isnull=True)),
                                                       name="coupon_valid_discount_cap_type"),
                     models.CheckConstraint(condition=Q(is_deleted=False) | Q(is_active=False),
                                            name="deleted_coupon_must_be_disabled"),]
               
                                           
    def clean(self):
        super().clean()
        errors={}

        if self.coupon_code:
            self.coupon_code=self.coupon_code.strip().upper()

        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                errors["end_date"] = (
                    "Expiry date cannot be before the start date.")

        if self.discount_type == "percentage":
            if self.discount_value is not None:
                if self.discount_value > Decimal("100.00"):
                    errors["discount_value"] = (
                        "Percentage discount cannot exceed 100%."
                    )

            if self.maximum_discount_percentage is not None:
                errors["maximum_discount_percentage"] = (
                    "Maximum discount percentage is not applicable to percentage coupons."
                )
        elif self.discount_type == "fixed":
            if self.maximum_discount_amount is not None:
                errors["maximum_discount_amount"] = (
                    "Maximum discount amount is not applicable to flat coupons."
                )
        if self.is_deleted and self.is_active:
            errors["is_active"] = (
                "A deleted coupon cannot be active."
            )
        if self.discount_type == "percentage":
            if (
                self.minimum_order_amount is None
                or self.minimum_order_amount < Decimal("4000.00")
            ):
                errors["minimum_order_amount"] = (
                    "Minimum order amount must be at least ₹4,000."
                )
        elif self.discount_type == "fixed":
            if self.minimum_order_amount != Decimal("0.00"):
                errors["minimum_order_amount"] = (
                    "Flat coupons do not have a minimum purchase requirement."
                )
                if errors:
                    raise ValidationError(errors)
    def save(self, *args, **kwargs):
        self.coupon_code = self.coupon_code.strip().upper()
        super().save(*args, **kwargs)

    @property
    def used_count(self):
        return self.usages.filter(status="used").count()

    @property
    def reserved_count(self):
        return self.usages.filter(status="reserved").count()

    @property
    def remaining_usage(self):
        return max(0,
            self.coupon_usage_limit -
            self.used_count -
            self.reserved_count
        )

    @property
    def status(self):
        today = timezone.localdate()

        if self.is_deleted:
            return "Deleted"
        if today > self.end_date:
            return "Expired"
        if not self.is_active:
            return "Disabled"
        if today < self.start_date:
            return "Upcoming"
        if self.remaining_usage == 0:
            return "Exhausted"
        return "Active"

    def __str__(self):
        return self.coupon_code  

class CouponUsage(models.Model):
    STATUS_CHOICES = [
        ("reserved", "Reserved"),
        ("used", "Used"),
        ("released", "Released"),
    ]

    coupon = models.ForeignKey(Coupon,on_delete=models.PROTECT,
        related_name="usages"
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,
        related_name="coupon_usages"
    )
    order = models.OneToOneField("orders.Order",on_delete=models.PROTECT,
        related_name="coupon_usage"
    )
    discount_amount = models.DecimalField(max_digits=12,decimal_places=2,
                                          validators=[MinValueValidator(Decimal("0.01"))]
    )
    status = models.CharField(max_length=10,choices=STATUS_CHOICES,default="reserved"
    )
    used_at = models.DateTimeField(null=True,blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(discount_amount__gt=0),
                name="coupon_usage_positive_discount"
            ),
            models.CheckConstraint(condition=Q(status__in=["reserved", "used", "released"]),
                name="coupon_usage_valid_status"
            ),
            models.CheckConstraint(condition=(~Q(status="used") |Q(used_at__isnull=False)),
                name="used_coupon_requires_used_at"
            ),
        ]
        indexes = [models.Index(fields=["coupon", "status"]),
                   models.Index(fields=["user", "status"]),
        ]

    def clean(self):
        super().clean()

        if self.order_id and self.user_id:
            if self.order.user_id != self.user_id:
                raise ValidationError({
                    "user": "Coupon user must match the order owner."
                })

    def __str__(self):
        return f"{self.coupon.coupon_code} - {self.order.order_number}"