import logging
import urllib.parse
from decimal import Decimal
from django.contrib import messages
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db.models import Q, Sum
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from io import BytesIO
from xhtml2pdf import pisa

from .models import Customer, Invoice, InvoiceItem
from .vision import BagDetails, detect_bag_details

logger = logging.getLogger(__name__)

STORE_NAME = "BIG CHOICE"
STORE_TAGLINE = "BAGS THAT GO WITH YOU"
STORE_ADDRESS = "Main Market Road"
QUICK_PRICES = [599, 899, 1199, 1599, 2499]

from pathlib import Path
from django.contrib.staticfiles import finders

STORE_NAME = "BIG CHOICE"
STORE_TAGLINE = "BAGS THAT GO WITH YOU"
STORE_ADDRESS = "Shop no 01,Padma Colony Padmakar Shopping Centre, near Union Bank Station Road (Virar West Mumbai), Mumbai, Maharashtra 401303"
STORE_HOURS = "Update with verified GBP hours"
STORE_INSTAGRAM = "https://www.instagram.com/bigchoicebags/"
GBP_LINK_1 = "https://share.google/UdB8coiS2p74jcKXz"
GBP_LINK_2 = "https://share.google/daN8vRjL1Pm84IUW3"
QUICK_PRICES = [599, 899, 1199, 1599, 2499]

from django.db.models import Count
from .pdf_engine import render_invoice_pdf

def _next_walkin_phone() -> str:
    # Generates a unique 10-digit walk-in code like 0000000001, 0000000002...
    existing = set(
        Customer.objects.filter(phone__startswith="0000").values_list("phone", flat=True)
    )
    seq = 1
    while True:
        candidate = f"0000{seq:06d}"
        if candidate not in existing:
            return candidate
        seq += 1

@require_GET
def customers_list(request):
    q = (request.GET.get("q") or "").strip()
    customers = Customer.objects.annotate(
        bill_count=Count("invoices", filter=Q(invoices__status="PAID"), distinct=True),
        total_spent=Sum("invoices__total_amount", filter=Q(invoices__status="PAID")),
    ).order_by("-created_at")

    if q:
        customers = customers.filter(
            Q(name__icontains=q) | Q(phone__icontains=q)
        )

    for c in customers:
        if c.total_spent is None:
            c.total_spent = Decimal("0.00")

    return render(
        request,
        "pos/customers_list.html",
        {
            "store_name": STORE_NAME,
            "customers": customers[:200],
            "q": q,
            "total_customers": customers.count(),
        },
    )

def format_customer_name(raw_name: str) -> str:
    cleaned = " ".join((raw_name or "").strip().split())
    if not cleaned:
        return ""
    return " ".join(part[0].upper() + part[1:] if len(part) > 1 else part.upper() for part in cleaned.split(" "))

def get_logo_uri() -> str:
    logo_path = finders.find("pos/img/big_choice_logo.png")
    if logo_path:
        return Path(logo_path).as_uri()
    return ""

@require_GET
def billing_view(request):
    return render(
        request,
        "pos/billing.html",
        {
            "store_name": STORE_NAME,
            "store_tagline": STORE_TAGLINE,
            "quick_prices": QUICK_PRICES,
        },
    )


@require_GET
def lookup_customer(request):
    raw_q = (
        request.GET.get("q")
        or request.GET.get("phone")
        or request.GET.get("customer_name")
        or ""
    ).strip()
    digits = "".join(ch for ch in raw_q if ch.isdigit())

    exact_match = Customer.objects.filter(phone=digits).first() if len(digits) >= 6 else None
    matches = Customer.objects.none()
    if raw_q:
        cond = Q(name__icontains=raw_q)
        if digits:
            cond = cond | Q(phone__icontains=digits)
        matches = Customer.objects.filter(cond).order_by("-created_at")[:6]

    return render(
        request,
        "partials/customer_lookup_results.html",
        {
            "exact_match": exact_match,
            "matches": matches,
        },
    )


@require_POST
def scan_bag(request):
    bag_file = request.FILES.get("bag_image")
    tag_file = request.FILES.get("tag_image")
    if not bag_file and not tag_file:
        return JsonResponse({"error": "No image received."}, status=400)

    try:
        bag_bytes = bag_file.read() if bag_file else b""
        tag_bytes = tag_file.read() if tag_file else None
        mime = (bag_file or tag_file).content_type or "image/jpeg"
        if mime == "application/octet-stream":
            mime = "image/jpeg"

        details = detect_bag_details(bag_bytes, mime_type=mime, tag_image_bytes=tag_bytes)
        payload = details.model_dump()
        payload["manual_entry"] = False
        return JsonResponse(payload)
    except Exception as exc:
        logger.warning("Scan fallback triggered: %s", exc)
        fallback = BagDetails().model_dump()
        fallback["manual_entry"] = True
        fallback["notice"] = "⚡ Manual entry ready"
        return JsonResponse(fallback, status=200)


@require_POST
def create_invoice(request):
    phone = "".join(ch for ch in request.POST.get("phone", "") if ch.isdigit())
    no_number = request.POST.get("no_number") == "1"
    raw_phone = request.POST.get("phone", "")
    phone = "".join(ch for ch in raw_phone if ch.isdigit())

    if not phone and no_number:
        phone = _next_walkin_phone()

    if not phone:
        messages.error(request, "Enter mobile number or select Walk-In.")
        return redirect("billing")

    customer_name = format_customer_name(request.POST.get("customer_name", ""))
    if not customer_name and phone.startswith("0000"):
        customer_name = "Walk-In Customer"

    customer, _ = Customer.objects.get_or_create(phone=phone)
    if customer_name and customer.name != customer_name:
        customer.name = customer_name
        customer.save(update_fields=["name"])
    customer_name = format_customer_name(request.POST.get("customer_name", ""))
    customer, _ = Customer.objects.get_or_create(phone=phone)
    if customer_name and customer.name != customer_name:
        customer.name = customer_name
        customer.save(update_fields=["name"])

    mrp = Decimal(request.POST.get("mrp") or "0")
    final_price = Decimal(request.POST.get("final_price") or "0")
    if mrp <= 0:
        mrp = final_price

    preset = request.POST.get("warranty_preset", "0")
    if preset == "custom":
        warranty_months = int(request.POST.get("custom_warranty_months") or "0")
    else:
        warranty_months = int(preset or "0")

    payment_mode = request.POST.get("payment_mode", "CASH")
    if payment_mode == "CASH":
        cash_paid, upi_paid = final_price, Decimal("0.00")
    elif payment_mode == "UPI":
        cash_paid, upi_paid = Decimal("0.00"), final_price
    else:
        raw_cash = request.POST.get("cash_paid")
        raw_upi = request.POST.get("upi_paid")
        if raw_cash and not raw_upi:
            cash_paid = Decimal(raw_cash)
            upi_paid = max(Decimal("0.00"), final_price - cash_paid)
        elif raw_upi and not raw_cash:
            upi_paid = Decimal(raw_upi)
            cash_paid = max(Decimal("0.00"), final_price - upi_paid)
        else:
            cash_paid = Decimal(raw_cash or "0")
            upi_paid = Decimal(raw_upi or "0")

    inv_num = f"BC-{timezone.now().strftime('%y%m%d')}-{Invoice.objects.count() + 1:04d}"
    invoice = Invoice.objects.create(
        invoice_number=inv_num,
        customer=customer,
        mrp_total=mrp,
        total_amount=final_price,
        payment_mode=payment_mode,
        cash_paid=cash_paid,
        upi_paid=upi_paid,
    )

    InvoiceItem.objects.create(
        invoice=invoice,
        bag_image=request.FILES.get("bag_image"),
        tag_image=request.FILES.get("tag_image"),
        brand_name=request.POST.get("brand_name", "").strip(),
        bag_type=request.POST.get("bag_type", "").strip(),
        color=request.POST.get("color", "").strip(),
        warranty_months=warranty_months,
        mrp=mrp,
        final_price=final_price,
    )

    discount_pct = 0
    if mrp > 0 and invoice.saved_amount > 0:
        discount_pct = int(round((invoice.saved_amount / mrp) * 100))

    pdf_bytes = render_invoice_pdf(
        {
            "invoice": invoice,
            "store_name": STORE_NAME,
            "store_tagline": STORE_TAGLINE,
            "store_address": STORE_ADDRESS,
            "store_hours": STORE_HOURS,
            "store_instagram": STORE_INSTAGRAM,
            "gbp_link_1": GBP_LINK_1,
            "gbp_link_2": GBP_LINK_2,
            "discount_pct": discount_pct,
            "any_warranty": any(i.has_warranty for i in invoice.items.all()),
        }
    )
    invoice.pdf_file.save(f"{inv_num}.pdf", ContentFile(pdf_bytes), save=True)
    return redirect("invoice_ready", token=invoice.public_token)


@require_GET
def download_invoice_pdf(request, token):
    invoice = get_object_or_404(Invoice, public_token=token)
    if not invoice.pdf_file:
        raise Http404("PDF not found")
    response = FileResponse(
        invoice.pdf_file.open("rb"),
        as_attachment=True,
        filename=f"{invoice.invoice_number}.pdf",
        content_type="application/pdf",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
def invoice_ready(request, token):
    invoice = get_object_or_404(Invoice, public_token=token)
    is_walkin_phone = invoice.customer.phone.startswith("0000")
    pdf_download_url = f"/invoice/{invoice.public_token}/pdf/"
    digits = "".join(ch for ch in invoice.customer.phone if ch.isdigit())
    wa_phone = f"91{digits}" if len(digits) == 10 else digits
    short_note = f"{STORE_NAME} · {invoice.invoice_number} · ₹{invoice.total_amount}"
    wa_url = f"https://wa.me/{wa_phone}?text={urllib.parse.quote(short_note)}"
    return render(
        request,
        "pos/invoice_ready.html",
        {
            "invoice": invoice,
            "store_name": STORE_NAME,
            "wa_url": wa_url,
            "pdf_download_url": pdf_download_url,
            "short_note": short_note,
            "is_walkin_phone": is_walkin_phone,
        },
    )


@require_GET
def sales_list(request):
    q = (request.GET.get("q") or "").strip()
    invoices = (
        Invoice.objects.select_related("customer")
        .prefetch_related("items")
        .order_by("-created_at")
    )
    if q:
        invoices = invoices.filter(
            Q(invoice_number__icontains=q)
            | Q(customer__name__icontains=q)
            | Q(customer__phone__icontains=q)
            | Q(items__brand_name__icontains=q)
            | Q(items__bag_type__icontains=q)
        ).distinct()

    paid_total = invoices.filter(status="PAID").aggregate(s=Sum("total_amount"))["s"] or Decimal("0.00")
    returned_total = invoices.filter(status="RETURNED").aggregate(s=Sum("total_amount"))["s"] or Decimal("0.00")

    return render(
        request,
        "pos/sales_list.html",
        {
            "store_name": STORE_NAME,
            "invoices": invoices[:100],
            "q": q,
            "paid_total": paid_total,
            "returned_total": returned_total,
        },
    )


@require_GET
def return_bill_view(request):
    recent = Invoice.objects.filter(status="PAID").order_by("-created_at")[:20]
    return render(
        request,
        "pos/return_bill.html",
        {"store_name": STORE_NAME, "invoices": recent},
    )


@require_POST
def mark_returned(request, invoice_id):
    invoice = get_object_or_404(Invoice, id=invoice_id)
    invoice.status = "RETURNED"
    invoice.returned_at = timezone.now()
    invoice.save(update_fields=["status", "returned_at"])
    return redirect("return_bill")


@require_GET
def close_day_view(request):
    call_command("send_daily_summary")
    messages.success(request, "✓")
    return redirect("billing")

