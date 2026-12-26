"""Value labels for exports, in English and Arabic (2026-12-18).

Copied from the screen translations (frontend/src/i18n/locales/*/common.json, groups `crm.<name>`)
so a spreadsheet uses the same wording as the application; a test keeps the two in step.
"""

VALUE_LABELS: dict[str, dict[str, dict[str, str]]] = {
    "en": {
        "source": {
            "all": "All sales",
            "channels": "Sales channels",
            "historical": "Historical sales",
            "historical_import": "Historical sales records",
            "engagement_center": "Engagement Center",
            "kent_wnl": "Kent WNL",
            "kent_fine_touch": "Kent Fine Touch",
            "ecommerce": "E-commerce platform",
        },
        "stage": {
            "lead": "Lead",
            "prospect": "Prospect",
            "customer": "Customer",
            "repeat_customer": "Repeat customer",
        },
        "customerType": {
            "individual": "Individual",
            "business": "Business",
        },
        "orderStatus": {
            "open": "In progress",
            "completed": "Completed",
            "cancelled": "Cancelled",
            "returned": "Returned",
            "unknown": "Not recorded",
        },
        "paymentStatus": {
            "paid": "Paid",
            "unpaid": "Unpaid",
            "refunded": "Refunded",
            "failed": "Failed",
            "unknown": "Not recorded",
        },
        "paymentKind": {
            "payment": "Payment",
            "refund": "Refund",
        },
        "paymentMethod": {
            "cod": "Cash on delivery",
            "cash": "Cash",
            "bank_qnb": "Bank transfer (QNB)",
            "bank_banque_misr": "Bank transfer (Banque Misr)",
            "wallet_orange": "Orange Cash wallet",
            "card": "Card",
            "instapay": "InstaPay",
            "unknown": "Not recorded",
        },
        "financialClass": {
            "confirmed": "Confirmed sale",
            "open": "In progress",
            "returned": "Returned",
            "cancelled": "Cancelled",
            "payment_unknown": "Payment status unknown",
            "not_paid": "Not paid (historical)",
            "unclassified": "Not classified",
            "register_record": "Customer-register record",
            "historical_return_entry": "Historical return entry",
        },
        "collectionBasis": {
            "gateway_verified": "Verified by payment gateway",
            "historical_ledger": "Historical record",
            "recorded_unverified": "Not verified",
        },
        "accountStatus": {
            "active": "Active",
            "disabled": "Disabled",
            "deleted": "Deleted from website",
            "none": "No website account",
            "unknown": "Unknown",
        },
    },
    "ar": {
        "source": {
            "all": "جميع المبيعات",
            "channels": "قنوات البيع",
            "historical": "المبيعات السابقة",
            "historical_import": "سجلات المبيعات السابقة",
            "engagement_center": "مركز خدمة العملاء",
            "kent_wnl": "Kent WNL",
            "kent_fine_touch": "Kent Fine Touch",
            "ecommerce": "منصة التجارة الإلكترونية",
        },
        "stage": {
            "lead": "عميل محتمل",
            "prospect": "عميل مؤهل",
            "customer": "عميل",
            "repeat_customer": "عميل متكرر",
        },
        "customerType": {
            "individual": "فرد",
            "business": "شركة",
        },
        "orderStatus": {
            "open": "قيد التنفيذ",
            "completed": "مكتمل",
            "cancelled": "ملغى",
            "returned": "مرتجع",
            "unknown": "غير مسجلة",
        },
        "paymentStatus": {
            "paid": "مدفوع",
            "unpaid": "غير مدفوع",
            "refunded": "مسترد",
            "failed": "فشل",
            "unknown": "غير مسجلة",
        },
        "paymentKind": {
            "payment": "دفعة",
            "refund": "استرداد",
        },
        "paymentMethod": {
            "cod": "الدفع عند الاستلام",
            "cash": "نقدًا",
            "bank_qnb": "تحويل بنكي (QNB)",
            "bank_banque_misr": "تحويل بنكي (بنك مصر)",
            "wallet_orange": "محفظة أورنج كاش",
            "card": "بطاقة",
            "instapay": "إنستاباي",
            "unknown": "غير مسجلة",
        },
        "financialClass": {
            "confirmed": "بيع مؤكد",
            "open": "قيد التنفيذ",
            "returned": "مرتجع",
            "cancelled": "ملغى",
            "payment_unknown": "حالة الدفع غير معروفة",
            "not_paid": "غير مدفوع (سجل سابق)",
            "unclassified": "غير مصنّف",
            "register_record": "سجل في كشف العملاء",
            "historical_return_entry": "قيد مرتجع تاريخي",
        },
        "collectionBasis": {
            "gateway_verified": "متحقق منه عبر بوابة الدفع",
            "historical_ledger": "سجل تاريخي",
            "recorded_unverified": "غير متحقق منه",
        },
        "accountStatus": {
            "active": "نشط",
            "disabled": "معطّل",
            "deleted": "محذوف من الموقع",
            "none": "لا يوجد حساب على الموقع",
            "unknown": "غير معروف",
        },
    },
}
