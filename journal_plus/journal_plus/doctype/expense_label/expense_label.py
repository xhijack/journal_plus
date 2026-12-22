# Copyright (c) 2025, PT Sopwer Teknologi Indonesia and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from journal_plus.permissions import can_view_confidential, sync_confidential_entries


class ExpenseLabel(Document):
	def validate(self):
		if self._was_confidential():
			self._check_confidential_access()

	def on_update(self):
		if self.is_confidential or self._was_confidential():
			sync_confidential_entries()

	def on_trash(self):
		if self.is_confidential:
			self._check_confidential_access()

	def _was_confidential(self):
		before = self.get_doc_before_save()
		return bool(before and before.is_confidential)

	def _check_confidential_access(self):
		"""Tanpa ini, menghapus centang di label akan membuka semua Expense Entry-nya."""
		if not can_view_confidential():
			frappe.throw(
				_("Only users with the Confidential Expense role can change a confidential Expense Label"),
				frappe.PermissionError,
			)
