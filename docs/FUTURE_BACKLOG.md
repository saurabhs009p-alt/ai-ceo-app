# Future Backlog (Parked — Not Deleted)

These components are part of the long-term [MASTER_BLUEPRINT.md](MASTER_BLUEPRINT.md) and are intentionally deferred until real business data, revenue, or user scale justifies their complexity and cost.

| Feature | Why Deferred Now | Unlock Trigger |
|---|---|---|
| Vector DB / Semantic Memory | SQLite exact queries are faster, free, and simpler under 10k records | > 5,000–10,000 unstructured memories / decision notes |
| Knowledge Graph | Relational foreign keys already model products, suppliers, quotes, and decisions cleanly | Complex multi-market, multi-tier supplier networks |
| PostgreSQL Migration | SQLite WAL handles solo-owner concurrency cleanly with zero ops cost | Multi-user deployment or high concurrent write traffic |
| 9 Separate Autonomous LLM Agents (ADEs) | Multiplies cost, latency, and error propagation without real workflows yet | Modular services proven profitable on real products |
| Unlimited Autonomous Purchasing | A single bug or bad supplier price risks real capital | Verified suppliers + automated payment/delivery reconciliation + owner sign-off |
| AI Media Studio / Local Media Models | No real product winners or creative performance data yet | Confirmed winning SKU needing rapid creative iteration |
| Custom Model Fine-Tuning | Requires real historical order/conversion dataset | >= 1,000 real labeled product/order outcomes |
| AI-to-AI Supplier Negotiation | Real wholesale suppliers operate on WhatsApp/email/portals, not AI protocols | Standardized partner APIs available |
| Multi-tenancy / API Gateway / Load Balancing | Single-owner stage with ~0 external traffic | External SaaS customers / > 100 active workspaces |
| Phase 8 Economic Simulation / Competitor Modeling | Garbage-in/garbage-out without live market history | >= 6 months of real sales, CAC, and return data |
