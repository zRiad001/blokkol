"""Every user-visible string in the GUI lives here (prepares for localisation)."""

from __future__ import annotations

APP_TITLE = "Blokkol"

# navigation
NAV_TRANSACTIONS = "Transactions"
NAV_ADD = "Add"
NAV_REPORTS = "Reports"
NAV_CATALOG = "Catalog"

# generic
SAVE = "Save"
CANCEL = "Cancel"
DELETE = "Delete"
ADD = "Add"
ALL = "All"
NONE_OPTION = "(none)"
CONFIRM_DELETE_TITLE = "Delete transaction?"
CONFIRM_DELETE_BODY = "The transaction and its items are hidden everywhere."
SAVED = "Saved"
DELETED = "Deleted"
NO_DATA = "No data for this selection."

# transactions list
SEARCH_HINT = "Search notes and items"
FILTER_DIRECTION = "Direction"
FILTER_MONTH = "Month"
NO_TRANSACTIONS = "No transactions yet. Use Add to enter the first one."
NO_ACCOUNTS = "Create an account first (Catalog)."
UNKNOWN_VENDOR = "(no vendor)"
SCHEDULED_SUFFIX = "scheduled"

DIRECTION_LABELS = {"out": "Out", "in": "In", "transfer": "Transfer"}

# edit screen
TITLE_NEW = "New transaction"
TITLE_EDIT = "Edit transaction"
F_ACCOUNT = "Account"
F_DIRECTION = "Direction"
F_TO_ACCOUNT = "Transfer to"
F_AMOUNT = "Amount"
F_ADJUSTMENT = "Adjustment (coupon -, fee +)"
F_WHEN = "When (YYYY-MM-DD HH:MM)"
F_VENDOR = "Vendor"
F_CATEGORY = "Category"
F_GROUP = "Group (trip, event...)"
F_TAGS = "Tags (comma separated)"
F_METHOD = "Method"
F_NOTE = "Note"
ITEMS_TITLE = "Items (optional)"
ITEM_NAME = "Item"
ITEM_QTY = "Qty"
ITEM_UNIT = "Unit"
ITEM_LIST = "List price"
ITEM_DISCOUNT = "Discount"
ADD_ITEM = "Add item"
ALLOCATE_REMAINDER = "Allocate the remainder"
UNALLOCATED_NAME = "Other / unallocated"

RECONCILE_NONE = "No items. That is fine; items are optional."
RECONCILE_OK = "Reconciled: items add up to the amount"
RECONCILE_UNDER = "Not allocated yet: {amount}"
RECONCILE_OVER = "Items exceed the amount by {amount}"
RECONCILE_INVALID = "Enter valid numbers to see the reconcile status"

# reports
R_PERIOD = "Month"
R_GROUP_BY = "Group by"
R_TRANSFERS = "Include transfers"
R_SUMMARY = "Summary"
R_PRODUCT = "Product price history"
R_PRODUCT_PICK = "Product"
R_CHEAPEST = "Cheapest vendor right now"
R_NO_PRODUCTS = "No products yet. Items linked to a product show up here."
GROUP_BY_LABELS = {
    "category": "Category",
    "vendor": "Vendor",
    "group": "Group",
    "month": "Month",
}
COL_INCOME = "In"
COL_SPENDING = "Out"
COL_NET = "Net"
TOTAL = "Total"

# catalog
C_ACCOUNTS = "Accounts"
C_VENDORS = "Vendors"
C_CATEGORIES = "Categories"
C_PRODUCTS = "Products"
C_GROUPS = "Groups"
C_NAME = "Name"
C_KIND = "Kind"
C_CURRENCY = "Currency"
C_PARENT = "Parent category"
C_BASE_UNIT = "Base unit (kg, l, piece)"
C_BRAND = "Brand"
C_ADDED = "Added {name}"
