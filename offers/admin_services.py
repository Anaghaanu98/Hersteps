from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.core.exceptions import ValidationError


def filter_offers(queryset, request, target_field):
    search_query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "")
    sort_by = request.GET.get("sort", "newest")
    today = timezone.localdate()

    if search_query:
        queryset = queryset.filter(
            Q(offer_name__icontains=search_query) |
            Q(**{
                f"{target_field}__name__icontains": search_query
            })
        )

    if status_filter == "active":
        queryset = queryset.filter(
            is_active=True,
            start_date__lte=today,
            end_date__gte=today
        )
    elif status_filter == "disabled":
        queryset = queryset.filter(is_active=False)
    elif status_filter == "expired":
        queryset = queryset.filter(
            is_active=True,
            end_date__lt=today
        )
    elif status_filter == "upcoming":
        queryset = queryset.filter(
            is_active=True,
            start_date__gt=today
        )

    sorting_options = {
        "newest": ("-created_at", "-pk"),
        "oldest": ("created_at", "pk"),
        "discount_high": ("-discount_percentage", "-pk"),
        "discount_low": ("discount_percentage", "pk"),
        "expiry": ("end_date", "pk")
    }

    queryset = queryset.order_by(
        *sorting_options.get(
            sort_by,
            sorting_options["newest"]
        )
    )

    return queryset, {
        "search_query": search_query,
        "status_filter": status_filter,
        "sort_by": sort_by
    }


@transaction.atomic
def save_offer(form, target_field):
    offer = form.save(commit=False)
    target = getattr(offer, target_field)
    target_model = type(target)

    target_ids = {target.pk}

    if offer.pk:
        offer_model = type(offer)
        existing_offer = offer_model.objects.select_for_update().get(
            pk=offer.pk
        )
        if existing_offer.is_deleted:
            raise ValidationError(
                "This offer has already been deleted."
            )
        target_ids.add(
            getattr(existing_offer, f"{target_field}_id")
        )

    locked_targets = {
        obj.pk: obj
        for obj in target_model.objects.select_for_update()
        .filter(pk__in=target_ids)
        .order_by("pk")
    }

    locked_target = locked_targets.get(target.pk)

    if locked_target is None:
        raise ValidationError("Selected item is no longer available.")

    if not locked_target.is_active:
        raise ValidationError("Selected item is currently disabled.")

    if target_field == "product":
        if not locked_target.category.is_active:
            raise ValidationError(
                "The selected product category is disabled."
            )

    setattr(offer, target_field, locked_target)

    offer.full_clean()
    offer.save()
    return offer


@transaction.atomic
def toggle_offer_status(offer_model, offer_id, target_field):
    offer = offer_model.objects.select_for_update().get(
        pk=offer_id,
        is_deleted=False
    )

    if offer.is_active:
        offer.is_active = False
    else:
        target = getattr(offer, target_field)
        target_model = type(target)

        target = target_model.objects.select_for_update().get(
            pk=target.pk
        )

        if offer.end_date < timezone.localdate():
            raise ValidationError(
                "An expired offer cannot be enabled."
            )

        if not target.is_active:
            raise ValidationError(
                "The selected item is currently disabled."
            )

        if target_field == "product":
            if not target.category.is_active:
                raise ValidationError(
                    "The product category is disabled."
                )

        setattr(offer, target_field, target)
        offer.is_active = True
        offer.full_clean()

    offer.save(
        update_fields=["is_active", "updated_at"]
    )
    return offer


@transaction.atomic
def delete_offer(offer_model, offer_id):
    offer = offer_model.objects.select_for_update().get(
        pk=offer_id,
        is_deleted=False
    )
    offer.is_deleted = True
    offer.is_active = False
    offer.save(
        update_fields=[
            "is_deleted",
            "is_active",
            "updated_at"
        ]
    )
    return offer