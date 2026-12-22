# Copyright (c) 2026, PT Sopwer Teknologi Indonesia and contributors
# For license information, please see license.txt

"""Access control for confidential Expense Entries (e.g. salaries).

An Expense Label can be marked `is_confidential`. Any Expense Entry that uses the label, or
one of its accounts, is flagged `is_confidential` too and is only visible to its creator and
to users with the Confidential Expense role.
"""

import frappe

# System Manager is left out on purpose. Administrator always passes because Frappe itself
# skips permission checks for that user.
CONFIDENTIAL_ROLE = "Confidential Expense"


def can_view_confidential(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or CONFIDENTIAL_ROLE in frappe.get_roles(user)


def expense_entry_query(user=None):
	"""permission_query_conditions: list view, report view, link search, frappe.get_list."""
	user = user or frappe.session.user
	if can_view_confidential(user):
		return ""

	return (
		"(`tabExpense Entry`.`is_confidential` = 0"
		f" or `tabExpense Entry`.`owner` = {frappe.db.escape(user, percent=False)})"
	)


def expense_entry_detail_query(user=None):
	"""Detail rows can be listed directly through the API, so filter them by their parent."""
	condition = expense_entry_query(user)
	if not condition:
		return ""

	return (
		"`tabExpense Entry Detail`.`parent` in"
		f" (select `tabExpense Entry`.`name` from `tabExpense Entry` where {condition})"
	)


def expense_entry_has_permission(doc, ptype=None, user=None):
	"""has_permission: access to a single document (form, URL, API, print).

	This hook can only deny; True means "continue with the standard role checks". It must be
	an explicit True because Frappe v16 treats None as a denial.
	"""
	user = user or frappe.session.user
	if not doc.get("is_confidential") or can_view_confidential(user):
		return True

	return doc.get("owner") == user


def get_confidential_sources():
	"""Return the (labels, accounts) that make a row confidential."""
	labels = set(frappe.get_all("Expense Label", filters={"is_confidential": 1}, pluck="name"))
	if not labels:
		return labels, set()

	accounts = frappe.get_all(
		"Expense Label Account",
		filters={"parenttype": "Expense Label", "parent": ["in", list(labels)]},
		pluck="account",
	)
	return labels, {account for account in accounts if account}


def is_confidential_row(row, labels, accounts):
	return row.get("expense_label") in labels or row.get("expense_account") in accounts


def sync_confidential_entries():
	"""Recompute `is_confidential` on all Expense Entries, including submitted ones.

	Called when a confidential label changes, so that existing entries are hidden as well.
	"""
	labels, accounts = get_confidential_sources()

	confidential = set()
	for fieldname, values in (("expense_label", labels), ("expense_account", accounts)):
		if values:
			confidential.update(
				frappe.get_all(
					"Expense Entry Detail",
					filters={"parenttype": "Expense Entry", fieldname: ["in", list(values)]},
					pluck="parent",
				)
			)

	flagged = set(frappe.get_all("Expense Entry", filters={"is_confidential": 1}, pluck="name"))

	for names, value in ((confidential - flagged, 1), (flagged - confidential, 0)):
		for name in names:
			frappe.db.set_value(
				"Expense Entry", name, "is_confidential", value, update_modified=False
			)
