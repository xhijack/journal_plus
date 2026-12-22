# Copyright (c) 2026, PT Sopwer Teknologi Indonesia and contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import nowdate

from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import (
	get_accounting_dimensions,
)

from journal_plus.bank_reconciliation import get_matching_queries

STAFF = "jp-staff@example.com"
MAKER = "jp-maker@example.com"
SYSTEM_MANAGER = "jp-sysman@example.com"
PAYROLL = "jp-payroll@example.com"

ALL_PATHS = {"list", "detail", "form"}


class TestConfidentialExpenseEntry(FrappeTestCase):
	def setUp(self):
		self.company = frappe.defaults.get_user_default("Company") or frappe.get_default("company")
		if not self.company:
			self.skipTest("No default company configured on this site.")

		self.cash_account = frappe.db.get_value(
			"Account",
			{"company": self.company, "is_group": 0, "account_type": ["in", ["Cash", "Bank"]]},
		)
		accounts = frappe.get_all(
			"Account",
			filters={"company": self.company, "root_type": "Expense", "is_group": 0},
			pluck="name",
			order_by="name",
			limit=2,
		)
		if not self.cash_account or len(accounts) < 2:
			self.skipTest("Need one cash/bank account and two expense accounts.")
		self.normal_account, self.salary_account = accounts

		self.make_user(STAFF, "Accounts User", "Accounts Manager")
		self.make_user(MAKER, "Accounts User")
		self.make_user(SYSTEM_MANAGER, "System Manager", "Accounts Manager")
		self.make_user(PAYROLL, "Accounts User", "Confidential Expense")

		self.normal_label = self.make_label("_Test JP Normal", self.normal_account)
		self.salary_label = self.make_label("_Test JP Salary", self.salary_account, confidential=1)

		self.mode_of_payment = "_Test Expense MOP"
		if not frappe.db.exists("Mode of Payment", self.mode_of_payment):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": self.mode_of_payment, "type": "Cash"}
			).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def make_user(self, email, *roles):
		if frappe.db.exists("User", email):
			return
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email, "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles(*roles)

	def make_label(self, title, account, confidential=0):
		return frappe.get_doc(
			{
				"doctype": "Expense Label",
				"title": title,
				"is_confidential": confidential,
				"accounts": [{"company": self.company, "account": account}],
			}
		).insert(ignore_permissions=True)

	def make_entry(self, *rows, owner=None):
		"""rows: (label, account)"""
		doc = frappe.get_doc(
			{
				"doctype": "Expense Entry",
				"title": "Test confidential",
				"company": self.company,
				"posting_date": nowdate(),
				"required_date": nowdate(),
				"mode_of_payment": self.mode_of_payment,
				"account_paid_from": self.cash_account,
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"cost_center": frappe.get_cached_value("Company", self.company, "cost_center"),
				"details": [
					{"expense_label": label.name, "expense_account": account, "amount": 1000}
					for label, account in rows
				],
			}
		)
		for dim in get_accounting_dimensions(as_list=False):
			doc.set(dim.fieldname, frappe.db.get_value(dim.document_type, {}, "name"))
		if owner:
			frappe.set_user(owner)
		doc.insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		return doc

	def make_salary_entry(self, **kwargs):
		return self.make_entry((self.salary_label, self.salary_account), **kwargs)

	def visible_via(self, user, doc):
		"""Return the access paths through which `user` can see `doc`."""
		frappe.set_user(user)
		try:
			paths = set()
			if frappe.get_list("Expense Entry", filters={"name": doc.name}):
				paths.add("list")
			if frappe.get_list(
				"Expense Entry Detail", filters={"parent": doc.name}, parent_doctype="Expense Entry"
			):
				paths.add("detail")
			if frappe.has_permission("Expense Entry", "read", doc=doc.name):
				paths.add("form")
			return paths
		finally:
			frappe.set_user("Administrator")

	def test_salary_hidden_from_staff_and_system_manager(self):
		doc = self.make_salary_entry()
		self.assertEqual(doc.is_confidential, 1)
		self.assertEqual(self.visible_via(STAFF, doc), set())
		self.assertEqual(self.visible_via(SYSTEM_MANAGER, doc), set())

	def test_salary_visible_to_confidential_role(self):
		self.assertEqual(self.visible_via(PAYROLL, self.make_salary_entry()), ALL_PATHS)

	def test_salary_visible_to_its_creator_only(self):
		doc = self.make_salary_entry(owner=MAKER)
		self.assertEqual(self.visible_via(MAKER, doc), ALL_PATHS)
		self.assertEqual(self.visible_via(STAFF, doc), set())

	def test_normal_entry_stays_visible(self):
		doc = self.make_entry((self.normal_label, self.normal_account))
		self.assertEqual(doc.is_confidential, 0)
		self.assertEqual(self.visible_via(STAFF, doc), ALL_PATHS)

	def test_hook_does_not_grant_access_without_role_permission(self):
		doc = self.make_entry((self.normal_label, self.normal_account))
		self.assertFalse(frappe.has_permission("Expense Entry", "read", doc=doc.name, user="Guest"))

	def test_one_confidential_row_marks_whole_entry(self):
		doc = self.make_entry(
			(self.normal_label, self.normal_account), (self.salary_label, self.salary_account)
		)
		self.assertEqual(doc.is_confidential, 1)

	def test_salary_account_with_normal_label_is_still_confidential(self):
		doc = self.make_entry((self.normal_label, self.salary_account))
		self.assertEqual(doc.is_confidential, 1)

	def test_marking_label_updates_submitted_entries(self):
		doc = self.make_entry((self.normal_label, self.normal_account))
		doc.submit()

		self.normal_label.is_confidential = 1
		self.normal_label.save()
		self.assertEqual(self.visible_via(STAFF, doc), set())

		self.normal_label.is_confidential = 0
		self.normal_label.save()
		self.assertEqual(self.visible_via(STAFF, doc), ALL_PATHS)

	def test_system_manager_cannot_unmark_or_delete_confidential_label(self):
		frappe.set_user(SYSTEM_MANAGER)
		label = frappe.get_doc("Expense Label", self.salary_label.name)
		label.is_confidential = 0
		self.assertRaises(frappe.PermissionError, label.save)
		self.assertRaises(
			frappe.PermissionError, frappe.delete_doc, "Expense Label", self.salary_label.name
		)

	def test_confidential_role_can_edit_confidential_label(self):
		frappe.set_user(PAYROLL)
		label = frappe.get_doc("Expense Label", self.salary_label.name)
		label.is_confidential = 0
		label.save()
		self.assertEqual(label.is_confidential, 0)

	def test_bank_reconciliation_hides_confidential_entries(self):
		doc = self.make_salary_entry()
		doc.submit()

		def candidates(user):
			frappe.set_user(user)
			queries = get_matching_queries(
				bank_account=self.cash_account,
				company=self.company,
				transaction=frappe._dict(withdrawal=1000),
				document_types=["expense_entry"],
				exact_match=False,
				account_from_to="paid_from",
				common_filters=frappe._dict(
					amount=1000, reference_no="", bank_account=self.cash_account
				),
			)
			return {row.name for query in queries for row in query.run(as_dict=True)}

		self.assertIn(doc.name, candidates(PAYROLL))
		self.assertNotIn(doc.name, candidates(STAFF))
