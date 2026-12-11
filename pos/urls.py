from django.urls import path
from . import views

urlpatterns = [
    path("", views.billing_view, name="billing"),
    path("customer/lookup/", views.lookup_customer, name="lookup_customer"),
    path("scan/", views.scan_bag, name="scan_bag"),
    path("invoice/create/", views.create_invoice, name="create_invoice"),
    path("invoice/<uuid:token>/", views.invoice_ready, name="invoice_ready"),
    path("invoice/<uuid:token>/pdf/", views.download_invoice_pdf, name="download_invoice_pdf"),
    path("sales/", views.sales_list, name="sales_list"),
    path("returns/", views.return_bill_view, name="return_bill"),
    path("returns/<int:invoice_id>/mark/", views.mark_returned, name="mark_returned"),
    path("day/close/", views.close_day_view, name="close_day"),
    path("customers/", views.customers_list, name="customers_list"),
]
