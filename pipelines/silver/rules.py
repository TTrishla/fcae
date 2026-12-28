"""The data quality rules a transaction line is held to on its way from bronze to silver.

`problem` is SQL over the staged lines (sql/silver/lines.sql) that is true when the line has the problem.
What happens then:  reject = the line stays out of silver;  warn = only reported;  fix = silver corrects it.
"""
from __future__ import annotations

from typing import NamedTuple


class Rule(NamedTuple):
    name: str
    action: str
    description: str
    problem: str


def blank(*columns: str) -> str:
    return "(" + " OR ".join(f"coalesce({c}, '') = ''" for c in columns) + ")"


def unreadable(**typed: str) -> str:
    """Text was received, but it could not be read as the type (typed column = received column)."""
    return "(" + " OR ".join(f"({value} IS NULL AND coalesce({text}, '') <> '')" for value, text in typed.items()) + ")"


OUTCOME = {"reject": "rejected", "warn": "warning", "fix": "fixed"}   # the status when lines have the problem

CHECKS = [
    Rule("required_fields_present", "reject", "invoice, line, date, customer, amount and quantity are all present",
         blank("invoice_id", "line_id_text", "invoice_date_text", "customer_id", "amount_text", "quantity_text")),
    Rule("valid_types", "reject", "date, line, amount and quantity parse as date / integer / decimal",
         unreadable(invoice_date="invoice_date_text", line_id="line_id_text", revenue="amount_text",
                    quantity="quantity_text")),
    Rule("customer_matched", "reject", "line's customer_id exists in the customer file", "customer_name IS NULL"),
    Rule("product_matched", "reject", "line's product_id exists in the product file",
         "product_service_category IS NULL"),
    Rule("client_location_known", "reject", "line's client location is in the client config",
         "client_location IS NULL"),
    Rule("segment_assigned", "reject", "line has a customer segment (from its channel or the segment column)",
         blank("customer_segment")),
    Rule("exact_duplicate_line", "reject", "identical raw line already seen (re-export); first copy kept",
         "copy_number > 1"),
    Rule("refund_sign_consistent", "warn",
         "refund lines (with original invoice) are negative, other lines are not", "is_refund <> (revenue < 0)"),
    Rule("refund_links_to_invoice", "warn", "refund points to an invoice that exists",
         "is_refund AND NOT original_invoice_found"),
    Rule("zip_is_5_digits", "warn", "customer zip code is 5 digits",
         "NOT regexp_full_match(coalesce(zipcode, ''), '[0-9]{5}')"),
    Rule("zip_has_center_point", "warn", "zip code found in the Census Gazetteer (latitude/longitude available)",
         "zipcode IS NOT NULL AND latitude IS NULL"),
    Rule("street_address_present", "warn", "customer has a street address (otherwise zip-level only)",
         blank("street")),
    Rule("billing_address_used", "warn", "delivery address missing, billing address used",
         "address_source = 'billing'"),
    Rule("whitespace_trimmed", "fix", "leading/trailing spaces removed", "had_outer_spaces"),
]


def problems_sql() -> str:
    """A list with the names of the rules a line breaks."""
    cases = ", ".join(f"CASE WHEN {rule.problem} THEN '{rule.name}' END" for rule in CHECKS)
    return f"list_filter([{cases}], lambda broken: broken IS NOT NULL)"


def rules_values() -> str:
    """The rules as VALUES rows (order, name, action, status when broken, description)."""
    return ", ".join(f"({n}, '{r.name}', '{r.action}', '{OUTCOME[r.action]}', '{r.description.replace(chr(39), chr(39) * 2)}')"
                     for n, r in enumerate(CHECKS, 1))
