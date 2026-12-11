import uuid
from decimal import Decimal
from django.db import models
from django.utils import timezone


class Customer(models.Model):
    phone = models.CharField(max_length=15, unique=True, db_index=True)
    name = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name or 'Customer'} ({self.phone})"


class Invoice(models.Model):
    STATUS_CHOICES = [
        ("PAID", "Paid"),
        ("RETURNED", "Returned"),
    ]
    PAYMENT_CHOICES = [
        ("CASH", "Cash"),
        ("UPI", "UPI"),
        ("SPLIT", "Cash + UPI"),
    ]

    public_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    invoice_number = models.CharField(max_length=24, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="invoices")

    mrp_total = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)  # Final negotiated amount
    payment_mode = models.CharField(max_length=10, choices=PAYMENT_CHOICES, default="CASH")
    cash_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    upi_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="PAID")
    returned_at = models.DateTimeField(null=True, blank=True)
    pdf_file = models.FileField(upload_to="invoices/", blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    @property
    def saved_amount(self):
        diff = self.mrp_total - self.total_amount
        return diff if diff > 0 else Decimal("0.00")

    def __str__(self):
        return f"{self.invoice_number} - ₹{self.total_amount}"


class InvoiceItem(models.Model):
    WARRANTY_CHOICES = [
        (0, "No Warranty"),
        (1, "1 Mo"),
        (3, "3 Mo"),
        (6, "6 Mo"),
        (12, "12 Mo"),
        (24, "24 Mo"),
    ]

    invoice = models.ForeignKey(Invoice, related_name="items", on_delete=models.CASCADE)
    bag_image = models.ImageField(upload_to="bags/")
    tag_image = models.ImageField(upload_to="bag_tags/", blank=True, null=True)

    brand_name = models.CharField(max_length=100, blank=True)
    bag_type = models.CharField(max_length=100, blank=True)
    color = models.CharField(max_length=60, blank=True)

    # Keep warranty months flexible (0, 1, 3, 6, 12, 24, or custom integer)
    warranty_months = models.IntegerField(default=0)
    mrp = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    final_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    @property
    def has_warranty(self):
        return (self.warranty_months or 0) > 0

    def __str__(self):
        return f"{self.brand_name or 'Bag'} - {self.bag_type or 'Item'}"