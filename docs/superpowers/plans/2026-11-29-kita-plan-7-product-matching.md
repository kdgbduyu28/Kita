# Kita Plan 7: Product matching across channels

**Goal:** Each Shopee, Lazada and TikTok Shop listing is linked to one product in the seller's
catalog, so Kita can show one product's sales across every channel. Exact SKUs match by rule;
the rest get candidates by title similarity and price, and a model judges the close calls.
Anything below 0.85 confidence waits in a review queue.

## Decisions
- Pipeline per unmatched listing: (1) **SKU rule**: the listing SKU, with platform suffixes
  stripped, equals a product's `sku_base` → confidence 0.99; (2) **candidates**: top 3 products
  by cosine similarity of fastembed title embeddings (rapidfuzz token-set ratio if the model
  isn't available), with a price-closeness factor; (3) **LLM judge** through the router when the
  best candidate is under 0.9: returns the product id (or none), a confidence and a reason;
  validated to be one of the candidates.
- The demo catalog leaves 40% of marketplace SKUs blank or seller-custom, so matching has real
  work to do. The generator's `GListing.product_id` is the ground truth for the eval.
- Confirmations and rejections are human decisions (`method = human`) and are never overwritten
  by a re-run; rejections and overrides become `eval_candidates` (source `matching`).

## Tasks
1. Migration 0009: `listing_product_matches` (seller RLS; listing unique), `eval_candidates`
   source check gains `matching`.
2. Generator: blank/custom SKUs on 40% of marketplace listings.
3. `kita/domain/matching.py` (rules + candidates) and `kita/ai/matcher.py` (judge).
4. API `kita/api/products.py`: `POST /matching/run`, `GET /matching?status=`,
   `POST /matching/{id}/decide {product_id|null}`, `GET /products` with sales by channel.
5. Frontend `pages/Products.tsx` (catalog with sales by channel + review queue); nav tab.
6. Eval `evals/matching/run.py`: precision and recall at 0.85 for `rules`, `rules+embedding`,
   and `+llm:<route>`.
