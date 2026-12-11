import os
from decimal import Decimal
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.utils import timezone
from pos.models import Customer, Invoice


class Command(BaseCommand):
    help = "Send end-of-day sales, cash/UPI, returns, and customer summary to the store owner."

    def add_arguments(self, parser):
        parser.add_argument("--date", type=str, help="YYYY-MM-DD (defaults to today)")

    def handle(self, *args, **options):
        if options.get("date"):
            target_date = timezone.datetime.strptime(options["date"], "%Y-%m-%d").date()
        else:
            target_date = timezone.localdate()

        paid_qs = Invoice.objects.filter(created_at__date=target_date, status="PAID")
        returned_qs = Invoice.objects.filter(returned_at__date=target_date, status="RETURNED")
        new_customers = Customer.objects.filter(created_at__date=target_date)

        net_sales = paid_qs.aggregate(s=Sum("total_amount"))["s"] or Decimal("0.00")
        cash_total = paid_qs.aggregate(s=Sum("cash_paid"))["s"] or Decimal("0.00")
        upi_total = paid_qs.aggregate(s=Sum("upi_paid"))["s"] or Decimal("0.00")
        return_total = returned_qs.aggregate(s=Sum("total_amount"))["s"] or Decimal("0.00")

        customer_lines = [
            f"- {c.name or 'Customer'}: {c.phone}" for c in new_customers
        ] or ["None"]

        body = (
            f"Daily Store Summary ({target_date})\n"
            f"----------------------------------------\n"
            f"Paid Bills Count : {paid_qs.count()}\n"
            f"Net Sales        : ₹{net_sales}\n"
            f"  - Cash         : ₹{cash_total}\n"
            f"  - UPI          : ₹{upi_total}\n"
            f"Returned Bills   : {returned_qs.count()} (₹{return_total})\n"
            f"New Customers    : {new_customers.count()}\n\n"
            f"Customers Added Today:\n" + "\n".join(customer_lines)
        )

        owner_email = os.environ.get("OWNER_EMAIL")
        if owner_email:
            send_mail(
                subject=f"Daily Summary — {target_date} (₹{net_sales})",
                message=body,
                from_email=os.environ.get("DEFAULT_FROM_EMAIL", owner_email),
                recipient_list=[owner_email],
                fail_silently=False,
            )

        self.stdout.write(self.style.SUCCESS(f"Summary prepared for {target_date}: Net ₹{net_sales}"))