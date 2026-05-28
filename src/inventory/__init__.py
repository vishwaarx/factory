"""Inventory + supply chain depth layer.

Three concerns:
- finished_vehicles: completed QC-cleared vehicles waiting to be allocated (fast path)
- wip_tracker:        vehicles currently in production that can absorb a late-arriving order
- component_stock:    Tier 1 component receipts (system-wide visibility)
- supply_chain:       READ-ONLY Tier 1/2/3 depth (visibility into Agent 1's data)
"""
