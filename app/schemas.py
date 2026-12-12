from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str = Field(..., description="Item or service description")
    quantity: Optional[float] = Field(
        default=None, description="Item quantity if present"
    )
    unit_price: Optional[float] = Field(
        default=None, description="Unit price if present"
    )
    amount: Optional[float] = Field(
        default=None, description="Line total amount (quantity * unit_price)"
    )


class ExtractedInvoice(BaseModel):
    vendor: Optional[str] = Field(default=None, description="Vendor or merchant name")
    invoice_number: Optional[str] = Field(
        default=None, description="Invoice or receipt identifier"
    )
    date: Optional[str] = Field(
        default=None, description="Invoice date normalized to YYYY-MM-DD when possible"
    )
    currency: str = Field(default="USD", description="3-letter ISO currency code")
    line_items: List[LineItem] = Field(
        default_factory=list, description="Extracted invoice line items"
    )
    subtotal: Optional[float] = Field(
        default=None, description="Subtotal before tax, if stated"
    )
    tax: Optional[float] = Field(
        default=None, description="Tax amount (0.0 if explicitly zero or absent when total equals subtotal)"
    )
    total: Optional[float] = Field(default=None, description="Grand total amount")


class ValidationIssue(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    field: str
    message: str
    expected: Optional[str] = None
    actual: Optional[str] = None


class ValidationResult(BaseModel):
    is_valid: bool
    needs_human_review: bool
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_level: Literal["high", "medium", "low"]
    computed_items_sum: Optional[float] = None
    computed_expected_total: Optional[float] = None
    total_discrepancy: Optional[float] = None
    normalized_date: Optional[str] = None
    issues: List[ValidationIssue] = Field(default_factory=list)
    summary_banner: Optional[str] = None


class TextExtractRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Raw invoice or receipt text")
    mode: Literal["auto", "local", "llm"] = Field(
        default="auto",
        description="Extraction mode: auto uses configured LLM with local fallback",
    )


class ValidateEditRequest(BaseModel):
    extracted: ExtractedInvoice
    raw_text: Optional[str] = None


class ExtractionResponse(BaseModel):
    extraction_id: str
    source_type: Literal["pdf", "image", "text"]
    filename: Optional[str] = None
    raw_text: str
    extraction_method: str
    extracted: ExtractedInvoice
    validation: ValidationResult
    preview_data_url: Optional[str] = None
