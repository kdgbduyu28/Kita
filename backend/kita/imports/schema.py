"""The canonical settlement-report row every platform layout is mapped onto."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from kita.models.enums import EventType


class TargetField(StrEnum):
    order_external_id = "order_external_id"
    settled_on = "settled_on"
    gross = "gross"
    seller_voucher = "seller_voucher"
    commission = "commission"
    transaction_fee = "transaction_fee"
    service_fee = "service_fee"
    shipping_fee = "shipping_fee"
    shipping_subsidy = "shipping_subsidy"
    return_shipping = "return_shipping"
    refund = "refund"
    withholding_tax = "withholding_tax"
    net = "net"


REQUIRED = (
    TargetField.order_external_id,
    TargetField.settled_on,
    TargetField.gross,
    TargetField.net,
)

# Which money event each amount column becomes. Identity/date/net columns map to none.
FIELD_EVENT_TYPE: dict[TargetField, EventType | None] = {
    TargetField.order_external_id: None,
    TargetField.settled_on: None,
    TargetField.net: None,
    TargetField.gross: EventType.sale,
    TargetField.seller_voucher: EventType.seller_voucher,
    TargetField.commission: EventType.commission,
    TargetField.transaction_fee: EventType.transaction_fee,
    TargetField.service_fee: EventType.service_fee,
    TargetField.shipping_fee: EventType.shipping_fee_charged,
    TargetField.shipping_subsidy: EventType.shipping_subsidy,
    TargetField.return_shipping: EventType.return_shipping,
    TargetField.refund: EventType.refund,
    TargetField.withholding_tax: EventType.withholding_tax,
}

# Plain-English meaning of each field, used in the UI and in the mapper prompt.
FIELD_HELP: dict[TargetField, str] = {
    TargetField.order_external_id: "the platform's order number",
    TargetField.settled_on: "the date the money for this order was released or settled",
    TargetField.gross: "product price paid by the buyer before any deductions",
    TargetField.seller_voucher: "voucher or discount funded by the seller",
    TargetField.commission: "the platform's commission",
    TargetField.transaction_fee: "payment or transaction fee",
    TargetField.service_fee: "service or program fee (e.g. free-shipping programme)",
    TargetField.shipping_fee: "shipping fee charged to the seller",
    TargetField.shipping_subsidy: "shipping rebate or subsidy given to the seller",
    TargetField.return_shipping: "return or reverse-logistics shipping fee",
    TargetField.refund: "amount refunded to the buyer",
    TargetField.withholding_tax: "withholding tax (RR 16-2023, 1% on half of gross remittance)",
    TargetField.net: "the final amount released to the seller for this order",
}

CONFIDENCE_THRESHOLD = 0.8


class ColumnMapping(BaseModel):
    field: TargetField
    source: str | None = Field(description="exact header text, or null if the file has none")
    negate: bool = Field(
        default=False,
        description="true if the file shows this deduction as a positive number",
    )
    confidence: float = Field(ge=0, le=1)


class Mapping(BaseModel):
    columns: list[ColumnMapping]
    date_format: str = "%Y-%m-%d"
    header_row: int = 0
    method: Literal["known", "rules", "llm"] = "rules"
    route: str | None = None

    def get(self, field: TargetField) -> ColumnMapping | None:
        return next((c for c in self.columns if c.field == field), None)

    def low_confidence(self) -> list[TargetField]:
        low = []
        for f in REQUIRED:
            c = self.get(f)
            if c is None or c.source is None or c.confidence < CONFIDENCE_THRESHOLD:
                low.append(f)
        low += [
            c.field
            for c in self.columns
            if c.field not in REQUIRED and c.source and c.confidence < CONFIDENCE_THRESHOLD
        ]
        return low

    def min_required_confidence(self) -> float:
        scores = [(c.confidence if c and c.source else 0.0) for c in map(self.get, REQUIRED)]
        return min(scores)
