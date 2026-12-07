# StockWise AI

Inventory and procurement management for African SMEs, initially targeting Lesotho.

## Project status

The repository contains product, inventory movement, and sales APIs; local owner/staff identities and sessions; and owner/staff authorization for the implemented product, inventory, and sales routes. The owner can transfer installation ownership to an active staff member who has completed password setup; the transfer requires the current password, demotes the former owner, revokes both accounts' sessions, and writes immutable audit history. New sales reject inactive products, and historical sales remain readable. New sales and their generated ISSUE movements, as well as manual RECEIVE, ISSUE, and ADJUSTMENT movements, retain the authenticated owner's actor identity, enforced by model/migration constraints and verified with tests. Product units are immutable after a balance or movement history exists, and sales dated more than five minutes in the future are rejected. Sales are recorded when submitted; StockWise does not schedule future sales or defer their inventory deductions. The frontend is a React/Vite starter without authentication workflows. Reorder recommendations, dashboard, AI explanations, purchasing, CSV workflows, and Docker deployment are not yet implemented. Complete physical-count semantics and reason codes remain outstanding requirements.

## Documentation

- [Product requirements](docs/PRD.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Database and migrations](docs/DATABASE.md)
- [Authentication](docs/AUTHENTICATION.md)
- [Business rules](docs/BUSINESS_RULES.md)
- [API specification](docs/API_SPECIFICATION.md)
- [MVP implementation plan](docs/MVP_IMPLEMENTATION_PLAN.md)
- [Testing strategy](docs/TESTING_STRATEGY.md)
- [Deployment](docs/DEPLOYMENT.md)

The documentation distinguishes current implementation from approved target behavior. See the implementation plan before treating a proposed capability as available.
