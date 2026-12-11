app_name = "multi_cloud_storage"
app_title = "MultiCloud Storage"
app_publisher = "Bhushan Barbuddhe"
app_description = "MultiCloud Storage is a multi-cloud file storage app for the Frappe framework that supports Amazon S3 and Google Cloud Storage (GCS)."
app_email = "frappeteam@dhwaniris.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "multi_cloud_storage",
# 		"logo": "/assets/multi_cloud_storage/logo.png",
# 		"title": "MultiCloud Storage",
# 		"route": "/multi_cloud_storage",
# 		"has_permission": "multi_cloud_storage.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/multi_cloud_storage/css/multi_cloud_storage.css"
# app_include_js = "/assets/multi_cloud_storage/js/multi_cloud_storage.js"

# include js, css files in header of web template
# web_include_css = "/assets/multi_cloud_storage/css/multi_cloud_storage.css"
# web_include_js = "/assets/multi_cloud_storage/js/multi_cloud_storage.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "multi_cloud_storage/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "multi_cloud_storage/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "multi_cloud_storage.utils.jinja_methods",
# 	"filters": "multi_cloud_storage.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "multi_cloud_storage.install.before_install"
# after_install = "multi_cloud_storage.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "multi_cloud_storage.uninstall.before_uninstall"
# after_uninstall = "multi_cloud_storage.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "multi_cloud_storage.utils.before_app_install"
# after_app_install = "multi_cloud_storage.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "multi_cloud_storage.utils.before_app_uninstall"
# after_app_uninstall = "multi_cloud_storage.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "multi_cloud_storage.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------

# Serve File.get_content() from the cloud for files this app has moved there.
extend_doctype_class = {"File": ["multi_cloud_storage.overrides.file.CloudFile"]}

doc_events = {
	"File": {
		"after_insert": "multi_cloud_storage.controller.file_upload_to_cloud",
		"on_trash": "multi_cloud_storage.controller.delete_from_cloud",
	}
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"multi_cloud_storage.tasks.all"
# 	],
# 	"daily": [
# 		"multi_cloud_storage.tasks.daily"
# 	],
# 	"hourly": [
# 		"multi_cloud_storage.tasks.hourly"
# 	],
# 	"weekly": [
# 		"multi_cloud_storage.tasks.weekly"
# 	],
# 	"monthly": [
# 		"multi_cloud_storage.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "multi_cloud_storage.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "multi_cloud_storage.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "multi_cloud_storage.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "multi_cloud_storage.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["multi_cloud_storage.utils.before_request"]
# after_request = ["multi_cloud_storage.utils.after_request"]

# Job Events
# ----------
# before_job = ["multi_cloud_storage.utils.before_job"]
# after_job = ["multi_cloud_storage.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"multi_cloud_storage.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
