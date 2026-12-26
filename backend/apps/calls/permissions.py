"""Operational permissions (T005: checks are on permission codenames, never group names).

Seeded to the roles by migration calls.0002:
- Agent: `calls.handle_calls` (own availability, own calls, own history).
- Super Admin: `calls.view_operations` (overview, all call history) and `calls.run_simulation`.
"""

from apps.accounts.permissions import require

HANDLE_CALLS = "calls.handle_calls"
VIEW_OPERATIONS = "calls.view_operations"
RUN_SIMULATION = "calls.run_simulation"
# Customer records (seeded by business.0002); needed to schedule a follow-up from a profile.
VIEW_CUSTOMERS = "business.view_customers"

CanHandleCalls = require(HANDLE_CALLS)
CanViewOperations = require(VIEW_OPERATIONS)
CanRunSimulation = require(RUN_SIMULATION)
CanViewCustomers = require(VIEW_CUSTOMERS)
