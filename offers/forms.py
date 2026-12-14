
from decimal import Decimal
from django import forms
from django.utils import timezone
from admin_panel.models import Product, Category
from .models import ProductOffer, CategoryOffer


class BaseOfferForm(forms.ModelForm):
    offer_name = forms.CharField(
        max_length=100,
        strip=True,
        widget=forms.TextInput(attrs={
            "class": "form-input",
            "placeholder": "Enter offer name"
        })
    )
    discount_percentage = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.01"),
        max_value=Decimal("70.00"),
        widget=forms.NumberInput(attrs={
            "class": "form-input",
            "placeholder": "Enter discount percentage",
            "min": "0.01",
            "max": "70",
            "step": "0.01"
        })
    )
    start_date = forms.DateField(
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={
                "class": "form-input",
                "type": "date"
            }
        )
    )
    end_date = forms.DateField(
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={
                "class": "form-input",
                "type": "date"
            }
        )
    )
    is_active = forms.TypedChoiceField(
        choices=[
            ("True", "Active"),
            ("False", "Disabled")
        ],
        coerce=lambda value: value == "True",
        initial="True",
        widget=forms.Select(attrs={
            "class": "form-input"
        })
    )

    def clean_offer_name(self):
        offer_name = self.cleaned_data["offer_name"].strip()
        if not offer_name:
            raise forms.ValidationError(
                "Offer name is required."
            )
        return offer_name

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        today = timezone.localdate()
        if start_date and end_date:
            if end_date < start_date:
                self.add_error(
                    "end_date",
                    "End date cannot be before start date."
                )
            elif not self.instance.pk and end_date < today:
                self.add_error(
                    "end_date",
                    "End date cannot be in the past."
                )
        return cleaned_data


class ProductOfferForm(BaseOfferForm):
    class Meta:
        model = ProductOffer
        fields = [
            "offer_name",
            "product",
            "discount_percentage",
            "start_date",
            "end_date",
            "is_active"
        ]
        widgets = {
            "product": forms.Select(attrs={
                "class": "form-input"
            })
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        products = Product.objects.filter(
            is_active=True,
            category__is_active=True
        )
        if self.instance.pk:
            from django.db.models import Q
            products = Product.objects.filter(
                Q(is_active=True, category__is_active=True) |
                Q(pk=self.instance.product_id)
            )
        self.fields["product"].queryset = products.select_related(
            "category"
        ).order_by("name")
        self.fields["product"].empty_label = "Select a product"

    def clean_product(self):
        product = self.cleaned_data["product"]
        if not product.is_active or not product.category.is_active:
            raise forms.ValidationError(
                "Please select an active product belonging to an active category."
            )
        return product


class CategoryOfferForm(BaseOfferForm):
    class Meta:
        model = CategoryOffer
        fields = [
            "offer_name",
            "category",
            "discount_percentage",
            "start_date",
            "end_date",
            "is_active"
        ]
        widgets = {
            "category": forms.Select(attrs={
                "class": "form-input"
            })
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        categories = Category.objects.filter(is_active=True)
        if self.instance.pk:
            from django.db.models import Q
            categories = Category.objects.filter(
                Q(is_active=True) |
                Q(pk=self.instance.category_id)
            )
        self.fields["category"].queryset = categories.order_by(
            "name"
        )
        self.fields["category"].empty_label = "Select a category"

    def clean_category(self):
        category = self.cleaned_data["category"]
        if not category.is_active:
            raise forms.ValidationError(
                "Please select an active category."
            )
        return category
