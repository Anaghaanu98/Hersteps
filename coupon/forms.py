from django import forms
from django.db.models import Q
from django.utils import timezone
from .models import Coupon
from decimal import Decimal

class CouponForm(forms.ModelForm):
    coupon_code = forms.CharField(
        max_length=30,
        widget=forms.TextInput(attrs={
            "class": "form-input",
            "placeholder": "Enter coupon code",
            "autocomplete": "off"
        })
    )
    is_active = forms.TypedChoiceField(
        choices=[
            ("True", "Active"),
            ("False", "Disabled")
        ],
        coerce=lambda value: value == "True",
        widget=forms.Select(attrs={
            "class": "form-input"
        })
    )
    minimum_order_amount = forms.DecimalField(
    required=False,
    max_digits=12,
    decimal_places=2,
    min_value=Decimal("0.00"),
    widget=forms.NumberInput(attrs={
        "class": "form-input",
        "min": "0",
        "step": "0.01"
    })
)

    class Meta:
        model = Coupon
        fields = [
            "coupon_code",
            "is_active",
            "discount_type",
            "discount_value",
            "minimum_order_amount",
            "maximum_discount_amount",
            "maximum_discount_percentage",
            "coupon_usage_limit",
            "start_date",
            "end_date"
        ]
        widgets = {
            "discount_type": forms.Select(attrs={
                "class": "form-input"
            }),
            "discount_value": forms.NumberInput(attrs={
                "class": "form-input",
                "min": "0.01",
                "step": "0.01",
                "placeholder": "Enter discount value"
            }),
            
            "maximum_discount_amount": forms.NumberInput(attrs={
                "class": "form-input",
                "min": "0.01",
                "step": "0.01",
                "placeholder": "Optional"
            }),
            "maximum_discount_percentage": forms.NumberInput(attrs={
                "class": "form-input",
                "min": "0.01",
                "max": "100",
                "step": "0.01",
                "placeholder": "Optional"
            }),
            "coupon_usage_limit": forms.NumberInput(attrs={
                "class": "form-input",
                "min": "1",
                "step": "1",
                "placeholder": "Enter usage limit"
            }),
            "start_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "class": "form-input",
                    "type": "date"
                }
            ),
            "end_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "class": "form-input",
                    "type": "date"
                }
            )
        }
        labels = {
            "end_date": "Expiry Date",
            "is_active": "Coupon Status",
            "coupon_usage_limit": "Usage Limit"
        }

    def clean_coupon_code(self):
        coupon_code = self.cleaned_data["coupon_code"].strip().upper()
        coupons = Coupon.objects.filter(
            coupon_code__iexact=coupon_code
        )
        if self.instance.pk:
            coupons = coupons.exclude(pk=self.instance.pk)
        if coupons.exists():
            raise forms.ValidationError(
                "A coupon with this code already exists."
            )
        return coupon_code

    def clean(self):
        cleaned_data = super().clean()
        discount_type = cleaned_data.get("discount_type")
        discount_value = cleaned_data.get("discount_value")
        maximum_discount_amount = cleaned_data.get(
            "maximum_discount_amount"
        )
        maximum_discount_percentage = cleaned_data.get(
            "maximum_discount_percentage"
        )
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        usage_limit = cleaned_data.get("coupon_usage_limit")
        today = timezone.localdate()
        minimum_order_amount = cleaned_data.get("minimum_order_amount")
        if discount_type == "percentage":
            if (
                minimum_order_amount is None
                or minimum_order_amount < Decimal("4000.00")
            ):
                self.add_error(
                    "minimum_order_amount",
                    "Minimum order amount must be at least ₹4,000."
                )
        elif discount_type == "fixed":
            cleaned_data["minimum_order_amount"] = Decimal("0.00")
            # Percentage coupon validation
            if discount_type == "percentage":
                if discount_value is not None and discount_value > 100:
                    self.add_error(
                        "discount_value",
                        "Percentage discount cannot exceed 100%."
                    )
            if maximum_discount_percentage is not None:
                self.add_error(
                    "maximum_discount_percentage",
                    "This field is not applicable to percentage coupons."
                )

        # Flat coupon validation
        elif discount_type == "fixed":
            if maximum_discount_amount is not None:
                self.add_error(
                    "maximum_discount_amount",
                    "This field is not applicable to flat coupons."
                )

        # Date validation
        if start_date and end_date:
            if end_date < start_date:
                self.add_error(
                    "end_date",
                    "Expiry date cannot be before the start date."
                )

        # Prevent creating already expired coupons
        if not self.instance.pk:
            if end_date and end_date < today:
                self.add_error(
                    "end_date",
                    "Expiry date cannot be in the past."
                )

        # Editing an existing coupon
        if self.instance.pk:
            allocated_count = self.instance.usages.filter(
                Q(status="used") | Q(status="reserved")
            ).count()

            if usage_limit is not None and usage_limit < allocated_count:
                self.add_error(
                    "coupon_usage_limit",
                    f"Usage limit cannot be less than {allocated_count}."
                )

        return cleaned_data