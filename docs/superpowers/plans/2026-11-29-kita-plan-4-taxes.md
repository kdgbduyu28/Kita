# Kita Plan 4: Withholding tax tracker and 2307 extraction

> Order note: the spec's Phase 5 (taxes) is built before Phase 4 (live connectors). The connectors
> can only be checked against the owner's PayMongo, Xendit and Shopify test accounts, so they wait
> for those; taxes are self-contained and PH-specific. Plans are numbered in build order.

**Goal:** Kita shows, per platform and quarter, what was withheld under RR 16-2023 according to the
ledger, what the rule says should have been withheld, and which BIR Form 2307 certificates are in,
missing or mismatched. Sellers upload 2307 PDFs; Kita extracts the fields with a model (text layer
first, page images for scans) and the seller confirms them.

**Verified facts (2026-11-29, sources in the spec's §1.2 and KPMG/PwC summaries):** RR 16-2023 took
effect 2024-01-11; RMC 8-2024 gave platforms 90 days from 2024-01-15; 1% on one-half of gross
remittances; sellers at or under ₱500,000 a year who file a sworn declaration are exempt; only
local sellers are covered.

## Constraints
- Certificate amounts are compared in code; the model only reads fields off the document.
- Demo certificates are generated PDFs titled "SAMPLE CERTIFICATE (demo, not an official BIR
  form)". They're not a copy of the BIR layout.
- Extraction: `pypdf` text layer → text prompt; no text layer → `pypdfium2` page images → vision
  prompt. Fields below 0.8 confidence are flagged for review. Real PDFs never go to Gemini.
- A mismatch is a gap over ₱1.00 between the certificate's tax withheld and the ledger's
  withholding for that platform and quarter.

## Tasks
1. `tax_certificates` table (seller RLS): channel_id, period (`YYYY-Qn`), payor_name, payor_tin,
   payee_tin, income_payment_centavos, tax_withheld_centavos, atc, filename, sha256, content,
   extraction jsonb (per-field value + confidence), method (`llm|sample|manual`), route, status
   (`needs_review|confirmed`), unique `(seller_id, sha256)`.
2. `kita/domain/withholding.py`: `quarter_of(d)`, `withholding_summary(db, year) -> list[TaxRow]`
   (ledger withheld, expected from the rule on settled sales, certificate, status
   `ok|missing|mismatch|no_withholding`), `find_tax_issues(db, as_of)` → exception drafts
   `missing_2307` (quarter ended > 30 days before as-of and no certificate) and `2307_mismatch`.
   Reconciliation includes them.
3. Generator: `kita/demo/certificates.py` renders 2307-style PDFs with reportlab for Q1–Q3 2026
   per marketplace, with one missing (Lazada Q3) and one understated (TikTok Q2, by ₱150.00);
   seeding stores them as confirmed `sample` certificates.
4. Provider attachments: `complete_json(..., images: list[bytes] | None)`. Ollama sends base64
   images; Gemini `types.Part.from_bytes`; Claude image blocks.
5. `kita/ai/extract_2307.py`: `extract_certificate(content, routes) -> CertificateFields` with
   per-field confidence, TIN format check (`\d{3}-\d{3}-\d{3}(-\d{3,5})?`), withheld ≈ 1% of
   income payment check (flag, not reject).
6. API `kita/api/taxes.py`: `GET /taxes/summary?year=`, `GET /taxes/certificates`,
   `POST /taxes/certificates` (upload; demo users only via `source=sample`),
   `POST /taxes/certificates/{id}/confirm`, sample 2307 downloads under `/demo/sample-certificates`.
   Frontend `pages/Taxes.tsx`; AppShell enables Taxes; Overview's 2307 card shows missing count.
7. Eval `evals/extract_2307/run.py`: 12 generated certificates with varied payors, amounts and
   periods; field-level exact match; route table like the mapper's.
