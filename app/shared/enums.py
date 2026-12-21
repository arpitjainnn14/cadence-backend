from enum import StrEnum


class BillingCycle(StrEnum):
    monthly = "monthly"
    quarterly = "quarterly"
    half_yearly = "half_yearly"
    yearly = "yearly"


class Currency(StrEnum):
    INR = "INR"
    USD = "USD"


class SubscriptionStatus(StrEnum):
    active = "active"
    paused = "paused"
    cancelled = "cancelled"


class PaymentMethodType(StrEnum):
    credit_card = "credit_card"
    upi = "upi"
    other = "other"
    gift_card = "gift_card"


class CardNetwork(StrEnum):
    visa = "visa"
    mastercard = "mastercard"
    rupay = "rupay"


class IouDirection(StrEnum):
    they_owe = "they_owe"  # "You get": they owe the owner
    i_owe = "i_owe"  # "You give": the owner owes them
