---
title: What Kita checks
---
# The checks

Every time it reconciles, Kita checks:
- that each payout equals the sum of the orders and fees in it (otherwise: payout doesn't add up);
- that each payout reached the bank or GCash within its window (otherwise: deposit missing), including two payouts arriving as one deposit. Kita only says a deposit is missing when it has that account's transactions from before the payout to after the window;
- that completed COD orders are paid out within 14 days;
- that returned orders have a refund;
- that no fee is charged twice on one order;
- that the share of sales a platform keeps in a payout isn't unusual for that platform (a robust z-score of 3.5 or more over at least 8 payouts);
- that each quarter's withholding has a matching 2307.

# What Kita doesn't do

Kita doesn't move money, file taxes or give tax advice. Every amount it shows comes from your ledger. AI features explain and read documents; they never compute totals.
