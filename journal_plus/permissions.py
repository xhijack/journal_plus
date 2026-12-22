# Copyright (c) 2026, PT Sopwer Teknologi Indonesia and contributors
# For license information, please see license.txt

"""Akses Expense Entry rahasia (mis. gaji).

Expense Label bisa ditandai `is_confidential`. Expense Entry yang memakai label itu, atau
salah satu akunnya, ikut bertanda `is_confidential` dan hanya terlihat oleh pembuatnya serta
user dengan role Confidential Expense.
"""

import frappe

# System Manager sengaja tidak termasuk. Administrator selalu lolos karena Frappe sendiri
# tidak menjalankan cek permission untuk user itu.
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
	"""Baris detail bisa di-list langsung lewat API, jadi ikut disaring lewat parent-nya."""
	condition = expense_entry_query(user)
	if not condition:
		return ""

	return (
		"`tabExpense Entry Detail`.`parent` in"
		f" (select `tabExpense Entry`.`name` from `tabExpense Entry` where {condition})"
	)


def expense_entry_has_permission(doc, ptype=None, user=None):
	"""has_permission: akses ke satu dokumen (form, URL, API, print).

	Hook ini hanya bisa menolak; True berarti lanjut ke cek role standar. Harus eksplisit
	True karena Frappe v16 menganggap None sebagai penolakan.
	"""
	user = user or frappe.session.user
	if not doc.get("is_confidential") or can_view_confidential(user):
		return True

	return doc.get("owner") == user


def get_confidential_sources():
	"""Return (labels, accounts) yang membuat sebuah baris dianggap rahasia."""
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
	"""Hitung ulang `is_confidential` semua Expense Entry, termasuk yang sudah submit.

	Dipanggil saat label rahasia berubah, supaya data lama ikut tersembunyi.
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
