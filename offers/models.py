from decimal import Decimal
from django.db import models
from django.db.models import Q, F
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from admin_panel.models import Product, Category


class BaseOffer(models.Model):
    offer_name = models.CharField(max_length=100)
    discount_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.01")),
            MaxValueValidator(Decimal("70.00"))
        ]
    )
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(discount_percentage__gt=0) &
                Q(discount_percentage__lte=70),
                name="%(class)s_valid_discount"
            ),
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="%(class)s_valid_date_range"
            )
        ]

    def clean(self):
        super().clean()
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValidationError({
                    "end_date": "End date cannot be before start date."
                })

    @property
    def status(self):
        today = timezone.localdate()
        if self.is_deleted:
            return "deleted"
        if not self.is_active:
            return "disabled"
        if today < self.start_date:
            return "upcoming"
        if today > self.end_date:
            return "expired"
        return "active"

    @property
    def is_available(self):
        return self.status == "active"


class ProductOffer(BaseOffer):
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="product_offers"
    )

    def __str__(self):
        return f"{self.offer_name} - {self.product.name}"

    def clean(self):
        super().clean()
        if not self.product_id or not self.start_date or not self.end_date:
            return
        if self.is_active and not self.is_deleted:
            overlapping_offers = ProductOffer.objects.filter(
                product_id=self.product_id,
                is_active=True,
                is_deleted=False,
                start_date__lte=self.end_date,
                end_date__gte=self.start_date
            ).exclude(pk=self.pk)
            if overlapping_offers.exists():
                raise ValidationError({
                    "product": "An active offer already exists for this product within the selected date range."
                })


class CategoryOffer(BaseOffer):
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="category_offers"
    )

    def __str__(self):
        return f"{self.offer_name} - {self.category.name}"

    def clean(self):
        super().clean()
        if not self.category_id or not self.start_date or not self.end_date:
            return
        if self.is_active and not self.is_deleted:
            overlapping_offers = CategoryOffer.objects.filter(
                category_id=self.category_id,
                is_active=True,
                is_deleted=False,
                start_date__lte=self.end_date,
                end_date__gte=self.start_date
            ).exclude(pk=self.pk)
            if overlapping_offers.exists():
                raise ValidationError({
                    "category": "An active offer already exists for this category within the selected date range."
                })