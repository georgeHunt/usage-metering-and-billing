# Usage Metering (SQLite, pure Python)

Single-file demo of SaaS-style usage metering.


### Quickstart

python billing_preview.py init --db demo.db

python billing_preview.py gen-sample --db demo.db --days 14

python billing_preview.py report --db demo.db --from 2025-07-01 --to 2025-07-31 > daily_usage.csv