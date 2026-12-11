# Copyright (c) 2026, Bhushan Barbuddhe and contributors
# For license information, please see license.txt

import gzip
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from multi_cloud_storage import controller
from multi_cloud_storage.backends.gcs_backend import GCSBackend
from multi_cloud_storage.backends.s3_backend import S3Backend
from multi_cloud_storage.overrides.file import CloudFile


def _config(provider):
	return frappe._dict(storage_provider=provider, enabled=1)


class TestGetBackend(IntegrationTestCase):
	"""
	Regression coverage for get_backend()'s per-provider lazy import.

	Historically controller.py imported S3Backend, GCSBackend and AzureBackend
	at module level. A missing optional SDK for *any one* provider (e.g. the
	azure-storage-blob / azure-identity packages not being installed) raised
	ModuleNotFoundError while importing controller.py itself, which broke
	every whitelisted method in the module -- including test_connection,
	file_upload_to_cloud and delete_from_cloud for providers that don't even
	need the missing package (S3, GCS). These tests lock in the fix: each
	provider's import is isolated, so one missing SDK can only ever affect
	its own provider.
	"""

	def test_returns_none_when_no_config(self):
		with patch("multi_cloud_storage.controller.get_config", return_value=None):
			self.assertIsNone(controller.get_backend(None))

	def test_returns_none_for_unknown_provider(self):
		self.assertIsNone(controller.get_backend(_config("Not A Real Provider")))

	def test_dispatches_to_s3_backend(self):
		backend = controller.get_backend(_config("Amazon S3"))
		self.assertIsInstance(backend, S3Backend)

	def test_dispatches_to_gcs_backend(self):
		backend = controller.get_backend(_config("Google Cloud Storage"))
		self.assertIsInstance(backend, GCSBackend)

	def test_missing_backend_dependency_raises_actionable_error(self):
		with patch("multi_cloud_storage.controller.importlib") as mock_importlib:
			mock_importlib.import_module.side_effect = ModuleNotFoundError("No module named 'azure'")
			with self.assertRaises(frappe.ValidationError) as ctx:
				controller.get_backend(_config("Azure Blob Storage"))
		message = str(ctx.exception)
		self.assertIn("bench pip install", message)
		self.assertIn("azure-storage-blob", message)
		self.assertIn("azure-identity", message)

	def test_missing_azure_dependency_does_not_break_other_providers(self):
		"""The exact regression from production: azure missing must not affect S3/GCS."""
		import importlib as real_importlib

		def fake_import_module(name, package=None):
			if "azure" in name:
				raise ModuleNotFoundError("No module named 'azure'")
			return real_importlib.import_module(name, package=package)

		with patch("multi_cloud_storage.controller.importlib") as mock_importlib:
			mock_importlib.import_module.side_effect = fake_import_module

			s3_backend = controller.get_backend(_config("Amazon S3"))
			self.assertIsInstance(s3_backend, S3Backend)

			gcs_backend = controller.get_backend(_config("Google Cloud Storage"))
			self.assertIsInstance(gcs_backend, GCSBackend)

			with self.assertRaises(frappe.ValidationError):
				controller.get_backend(_config("Azure Blob Storage"))


class _FakeBackend:
	"""In-memory stand-in used by the reconciliation-primitive tests below."""

	def __init__(self, existing_keys=None):
		self.existing_keys = set(existing_keys or [])
		self.exist_calls = []
		self.get_url_calls = []

	def object_exists(self, key, bucket_type="private"):
		self.exist_calls.append((key, bucket_type))
		return key in self.existing_keys

	def get_public_url(self, key):
		return f"https://fake-cloud.example.com/{key}"

	def get_url(self, key, file_name=None, bucket_type="private", as_attachment=False):
		self.get_url_calls.append((key, file_name, bucket_type, as_attachment))
		return f"https://fake-cloud.example.com/{key}?signed=1"


class TestComputeCloudReference(IntegrationTestCase):
	"""
	The core correction driving this whole feature: a private file's file_url must
	never be a raw signed URL (it expires in signed_url_expiry_time, default 300s) --
	it must always be the generate_file redirect that mints one on demand.
	"""

	def test_private_file_gets_generate_file_redirect_not_raw_url(self):
		backend = _FakeBackend()
		file_url, content_hash = controller._compute_cloud_reference(
			backend, "a/b.pdf", is_private=True, file_name="b.pdf"
		)
		self.assertEqual(content_hash, "private:a/b.pdf")
		self.assertTrue(file_url.startswith("/api/method/multi_cloud_storage.controller.generate_file?key="))
		self.assertIn("file_name=b.pdf", file_url)

	def test_public_file_gets_backend_public_url(self):
		backend = _FakeBackend()
		file_url, content_hash = controller._compute_cloud_reference(backend, "a/b.pdf", is_private=False)
		self.assertEqual(content_hash, "public:a/b.pdf")
		self.assertEqual(file_url, "https://fake-cloud.example.com/a/b.pdf")

	def test_public_file_without_get_public_url_falls_back(self):
		class NoPublicUrlBackend:
			pass

		file_url, _ = controller._compute_cloud_reference(
			NoPublicUrlBackend(), "a/b.pdf", is_private=False, public_fallback_url="/files/original.pdf"
		)
		self.assertEqual(file_url, "/files/original.pdf")


class TestLinkExistingObject(IntegrationTestCase):
	"""
	link_existing_object() is the primitive both the single-file admin endpoint and the
	bulk migration engine build on. The verify flag is the scale-critical bit: bulk
	callers (which already trust a freshly-scanned Cloud Storage Object Index) must be
	able to skip the live existence check entirely -- see the docstring in
	controller.py for why a per-row HEAD check doesn't scale to millions of rows.
	"""

	def setUp(self):
		super().setUp()
		self._file_docs = []

	def tearDown(self):
		for name in self._file_docs:
			try:
				frappe.delete_doc("File", name, force=True, ignore_permissions=True, delete_permanently=True)
			except Exception:
				pass
		super().tearDown()

	def _make_file(self, file_url):
		doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "x.pdf",
				"file_url": file_url,
				"is_private": 1,
				"content_hash": frappe.generate_hash(length=20),
			}
		).insert(ignore_permissions=True)
		self._file_docs.append(doc.name)
		return doc

	def test_no_backend_returns_no_backend(self):
		doc = self._make_file("https://legacy.example.com/a.pdf")
		result = controller.link_existing_object(
			doc, "a/x.pdf", "private", backend=None, config=frappe._dict(enabled=0)
		)
		self.assertEqual(result, "no_backend")

	def test_verify_true_checks_existence_and_reports_not_found(self):
		doc = self._make_file("https://legacy.example.com/a.pdf")
		backend = _FakeBackend(existing_keys=[])
		result = controller.link_existing_object(doc, "a/x.pdf", "private", backend=backend, verify=True)
		self.assertEqual(result, "not_found")
		self.assertEqual(backend.exist_calls, [("a/x.pdf", "private")])
		doc.reload()
		self.assertEqual(doc.file_url, "https://legacy.example.com/a.pdf")

	def test_verify_true_links_when_object_exists(self):
		doc = self._make_file("https://legacy.example.com/a.pdf")
		backend = _FakeBackend(existing_keys=["a/x.pdf"])
		result = controller.link_existing_object(doc, "a/x.pdf", "private", backend=backend, verify=True)
		self.assertEqual(result, "linked")
		doc.reload()
		self.assertEqual(doc.content_hash, "private:a/x.pdf")

	def test_verify_false_skips_existence_check_entirely(self):
		doc = self._make_file("https://legacy.example.com/a.pdf")
		backend = _FakeBackend(existing_keys=[])
		result = controller.link_existing_object(doc, "a/x.pdf", "private", backend=backend, verify=False)
		self.assertEqual(result, "linked")
		self.assertEqual(backend.exist_calls, [])
		doc.reload()
		self.assertEqual(doc.content_hash, "private:a/x.pdf")


class TestLookupByBasename(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self._index_rows = []

	def tearDown(self):
		for name in self._index_rows:
			try:
				frappe.delete_doc("Cloud Storage Object Index", name, force=True, ignore_permissions=True)
			except Exception:
				pass
		super().tearDown()

	def _index(self, key, bucket_type="private"):
		doc = frappe.get_doc(
			{
				"doctype": "Cloud Storage Object Index",
				"bucket_type": bucket_type,
				"object_key": key,
				"basename": key.rsplit("/", 1)[-1],
			}
		).insert(ignore_permissions=True)
		self._index_rows.append(doc.name)
		return doc

	def test_no_match_returns_empty_list(self):
		self.assertEqual(controller.lookup_by_basename("nothing-like-this.pdf"), [])

	def test_single_match_returned(self):
		basename = f"{frappe.generate_hash(length=8)}.pdf"
		self._index(f"a/{basename}")
		results = controller.lookup_by_basename(basename)
		self.assertEqual(len(results), 1)
		self.assertEqual(results[0]["key"], f"a/{basename}")

	def test_multiple_matches_all_returned(self):
		basename = f"{frappe.generate_hash(length=8)}.pdf"
		self._index(f"a/{basename}")
		self._index(f"b/{basename}")
		results = controller.lookup_by_basename(basename)
		self.assertEqual(len(results), 2)

	def test_bucket_type_filter_narrows_results(self):
		basename = f"{frappe.generate_hash(length=8)}.pdf"
		self._index(f"a/{basename}", bucket_type="private")
		self._index(f"b/{basename}", bucket_type="public")
		results = controller.lookup_by_basename(basename, bucket_type="private")
		self.assertEqual(len(results), 1)
		self.assertEqual(results[0]["bucket_type"], "private")

	def test_empty_basename_short_circuits_without_a_query(self):
		self.assertEqual(controller.lookup_by_basename(""), [])
		self.assertEqual(controller.lookup_by_basename(None), [])


class TestDeriveKeyFromUrl(IntegrationTestCase):
	def test_s3_uri(self):
		self.assertEqual(controller.derive_key_from_url("s3://my-bucket/a/b/c.pdf"), "a/b/c.pdf")

	def test_virtual_hosted_style_url(self):
		self.assertEqual(
			controller.derive_key_from_url("https://my-bucket.s3.ap-south-1.amazonaws.com/a/b/c.pdf"),
			"a/b/c.pdf",
		)

	def test_url_encoded_characters_are_decoded(self):
		self.assertEqual(
			controller.derive_key_from_url("https://my-bucket.s3.amazonaws.com/a%20b/c.pdf"),
			"a b/c.pdf",
		)

	def test_non_url_returns_none(self):
		self.assertIsNone(controller.derive_key_from_url("not-a-url-just-a-filename.pdf"))
		self.assertIsNone(controller.derive_key_from_url(""))
		self.assertIsNone(controller.derive_key_from_url(None))


class TestResolveViaHook(IntegrationTestCase):
	"""
	The read-side counterpart to the app's existing multi_cloud_storage_key_generator
	hook: a site supplies this to interpret its own legacy reference formats. Absence
	must be distinguishable from "found nothing" (None vs []), since callers fall back
	to a plain basename lookup only when no hook is configured at all.
	"""

	def test_no_hook_configured_returns_none(self):
		with patch.object(frappe, "get_hooks", return_value=None):
			self.assertIsNone(controller.resolve_via_hook("anything"))

	def test_hook_result_is_returned_as_is(self):
		candidates = [{"key": "a/b.pdf", "bucket_type": "private"}]
		with (
			patch.object(frappe, "get_hooks", return_value=["some.module.resolver"]),
			patch.object(frappe, "get_attr", return_value=lambda raw_reference: candidates),
		):
			self.assertEqual(controller.resolve_via_hook("legacy-ref"), candidates)

	def test_hook_exception_is_caught_and_logged_not_raised(self):
		def boom(raw_reference):
			raise RuntimeError("resolver blew up")

		with (
			patch.object(frappe, "get_hooks", return_value=["some.module.resolver"]),
			patch.object(frappe, "get_attr", return_value=boom),
			patch.object(frappe, "log_error") as mock_log_error,
		):
			result = controller.resolve_via_hook("legacy-ref")
		self.assertEqual(result, [])
		mock_log_error.assert_called_once()


class TestDefaultAsAttachment(IntegrationTestCase):
	"""
	Content-Disposition default: images/PDF/media preview inline (browser widgets),
	everything else (CSV exports, XML, archives, ...) forces a download. This is what
	lets existing file_url values -- generated long before as_attachment existed --
	behave correctly with no backfill needed.
	"""

	def test_image_defaults_to_inline(self):
		self.assertFalse(controller._default_as_attachment("photo.jpg"))
		self.assertFalse(controller._default_as_attachment("photo.PNG"))

	def test_pdf_defaults_to_inline(self):
		self.assertFalse(controller._default_as_attachment("statement.pdf"))

	def test_csv_defaults_to_attachment(self):
		self.assertTrue(controller._default_as_attachment("export.csv"))

	def test_unknown_extension_defaults_to_attachment(self):
		self.assertTrue(controller._default_as_attachment("data.xlsx"))
		self.assertTrue(controller._default_as_attachment("archive.zip"))

	def test_no_file_name_defaults_to_attachment(self):
		self.assertTrue(controller._default_as_attachment(None))
		self.assertTrue(controller._default_as_attachment(""))


class TestParseAsAttachment(IntegrationTestCase):
	def test_explicit_true_values_win_over_the_extension_default(self):
		self.assertTrue(controller._parse_as_attachment("1", "photo.jpg"))
		self.assertTrue(controller._parse_as_attachment("true", "photo.jpg"))
		self.assertTrue(controller._parse_as_attachment("yes", "photo.jpg"))

	def test_explicit_false_values_win_over_the_extension_default(self):
		self.assertFalse(controller._parse_as_attachment("0", "export.csv"))
		self.assertFalse(controller._parse_as_attachment("false", "export.csv"))

	def test_missing_value_falls_back_to_the_extension_default(self):
		self.assertFalse(controller._parse_as_attachment(None, "photo.jpg"))
		self.assertTrue(controller._parse_as_attachment(None, "export.csv"))
		self.assertFalse(controller._parse_as_attachment("", "photo.jpg"))


class TestGenerateFile(IntegrationTestCase):
	"""
	generate_file is the redirect every private file_url points at. It must pass the
	resolved as_attachment value through to the backend rather than just hardcoding
	inline or attachment -- that's the whole point of threading the flag through.
	The File-permission check has its own tests in TestGenerateFileAccess.
	"""

	def setUp(self):
		patcher = patch.object(controller, "_require_private_file_access")
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_redirects_with_inline_default_for_image(self):
		fake_backend = _FakeBackend()
		with patch.object(controller, "get_backend", lambda: fake_backend):
			controller.generate_file(key="private:a/photo.jpg", file_name="photo.jpg")
		self.assertEqual(fake_backend.get_url_calls, [("a/photo.jpg", "photo.jpg", "private", False)])
		self.assertEqual(frappe.local.response["type"], "redirect")

	def test_redirects_with_attachment_default_for_csv(self):
		fake_backend = _FakeBackend()
		with patch.object(controller, "get_backend", lambda: fake_backend):
			controller.generate_file(key="private:a/export.csv", file_name="export.csv")
		self.assertEqual(fake_backend.get_url_calls, [("a/export.csv", "export.csv", "private", True)])

	def test_explicit_as_attachment_overrides_the_default(self):
		fake_backend = _FakeBackend()
		with patch.object(controller, "get_backend", lambda: fake_backend):
			controller.generate_file(key="private:a/photo.jpg", file_name="photo.jpg", as_attachment="1")
		self.assertEqual(fake_backend.get_url_calls, [("a/photo.jpg", "photo.jpg", "private", True)])

	def test_no_backend_throws(self):
		with patch.object(controller, "get_backend", lambda: None):
			with self.assertRaises(frappe.ValidationError):
				controller.generate_file(key="private:a/b.pdf", file_name="b.pdf")

	def test_file_name_is_passed_through_without_extra_decoding(self):
		fake_backend = _FakeBackend()
		with patch.object(controller, "get_backend", lambda: fake_backend):
			controller.generate_file(key="private:a/b.pdf", file_name="100%25.pdf")
		self.assertEqual(fake_backend.get_url_calls[0][1], "100%25.pdf")


class TestGenerateFileAccess(IntegrationTestCase):
	"""A private key only yields a signed URL when the caller can read a File that points at it."""

	def _call(self, key, files, can_read):
		fake_backend = _FakeBackend()
		with (
			patch.object(controller, "get_backend", lambda: fake_backend),
			patch.object(controller.frappe, "get_all", return_value=files) as get_all,
			patch.object(controller.frappe, "has_permission", return_value=can_read) as has_perm,
		):
			controller.generate_file(key=key, file_name="b.pdf")
		return fake_backend, get_all, has_perm

	def test_private_key_with_readable_file_redirects(self):
		fake_backend, get_all, has_perm = self._call("private:a/b.pdf", ["FILE-1"], True)
		self.assertEqual(fake_backend.get_url_calls, [("a/b.pdf", "b.pdf", "private", False)])
		get_all.assert_any_call("File", filters={"content_hash": "private:a/b.pdf"}, pluck="name")
		has_perm.assert_called_once_with("File", "read", doc="FILE-1")

	def test_private_key_without_read_permission_is_refused(self):
		fake_backend = _FakeBackend()
		with (
			patch.object(controller, "get_backend", lambda: fake_backend),
			patch.object(controller.frappe, "get_all", return_value=["FILE-1"]),
			patch.object(controller.frappe, "has_permission", return_value=False),
		):
			with self.assertRaises(frappe.PermissionError):
				controller.generate_file(key="private:a/b.pdf", file_name="b.pdf")
		self.assertEqual(fake_backend.get_url_calls, [])

	def test_unknown_private_key_is_refused(self):
		fake_backend = _FakeBackend()
		with (
			patch.object(controller, "get_backend", lambda: fake_backend),
			patch.object(controller.frappe, "get_all", return_value=[]),
		):
			with self.assertRaises(frappe.PermissionError):
				controller.generate_file(key="private:a/made-up.pdf", file_name="b.pdf")
		self.assertEqual(fake_backend.get_url_calls, [])

	def test_key_without_prefix_is_treated_as_private(self):
		fake_backend = _FakeBackend()
		with (
			patch.object(controller, "get_backend", lambda: fake_backend),
			patch.object(controller.frappe, "get_all", return_value=[]) as get_all,
		):
			with self.assertRaises(frappe.PermissionError):
				controller.generate_file(key="a/b.pdf", file_name="b.pdf")
		get_all.assert_any_call("File", filters={"content_hash": "private:a/b.pdf"}, pluck="name")

	def test_public_key_skips_the_permission_check(self):
		fake_backend = _FakeBackend()
		with (
			patch.object(controller, "get_backend", lambda: fake_backend),
			patch.object(controller.frappe, "get_all") as get_all,
		):
			controller.generate_file(key="public:a/b.pdf", file_name="b.pdf")
		self.assertNotIn(("File",), [c.args[:1] for c in get_all.call_args_list])
		self.assertEqual(fake_backend.get_url_calls, [("a/b.pdf", "b.pdf", "public", False)])

	def test_any_readable_file_among_several_is_enough(self):
		with (
			patch.object(controller.frappe, "get_all", return_value=["F1", "F2"]),
			patch.object(controller.frappe, "has_permission", side_effect=[False, True]),
		):
			controller._require_private_file_access("private:a/b.pdf")


class TestDecodeKey(IntegrationTestCase):
	"""Keys are decoded only up to their private:/public: prefix; real percent signs survive."""

	def test_clean_key_is_unchanged(self):
		self.assertEqual(controller._decode_key("private:a/b.pdf"), "private:a/b.pdf")

	def test_single_encoded_prefix_is_decoded(self):
		self.assertEqual(controller._decode_key("private%3Aa/b.pdf"), "private:a/b.pdf")

	def test_double_encoded_prefix_is_decoded(self):
		self.assertEqual(controller._decode_key("private%253Aa%252Fb.pdf"), "private:a/b.pdf")

	def test_literal_percent_after_the_prefix_is_kept(self):
		self.assertEqual(controller._decode_key("private:a/100%25.pdf"), "private:a/100%25.pdf")

	def test_empty_and_none_pass_through(self):
		self.assertIsNone(controller._decode_key(None))
		self.assertEqual(controller._decode_key(""), "")


class _ByteBackend:
	"""Keeps uploaded bytes in memory; URLs look like real S3 ones so the app treats them as cloud."""

	def __init__(self):
		self.objects = {}

	def upload(self, file_path, key, content_type, is_private, file_name=None):
		with open(file_path, "rb") as f:
			self.objects[key] = f.read()

	def get_url(self, key, file_name=None, bucket_type="private", as_attachment=False):
		return f"https://{bucket_type}-bucket.s3.amazonaws.com/{key}?signature=x"

	def get_public_url(self, key):
		return f"https://public-bucket.s3.amazonaws.com/{key}"

	def fake_get(self, url, timeout=None):
		key = url.split(".s3.amazonaws.com/", 1)[1].split("?", 1)[0]
		return SimpleNamespace(content=self.objects[key], raise_for_status=lambda: None)


class _CloudFileTestCase(IntegrationTestCase):
	"""Real File inserts with the after_insert upload hook live, against an in-memory backend."""

	def setUp(self):
		self.backend = _ByteBackend()
		patchers = [
			patch.object(controller, "get_config", return_value=_config("Amazon S3")),
			patch.object(controller, "get_backend", return_value=self.backend),
			patch.object(controller.requests, "get", side_effect=self.backend.fake_get),
			patch.dict(frappe.local.conf, {controller.CONF_KEY: None}),
		]
		for patcher in patchers:
			patcher.start()
			self.addCleanup(patcher.stop)
		frappe.db.savepoint("mcs_test")
		self.addCleanup(frappe.db.rollback, save_point="mcs_test")

	def _file(self, content, attached_to_doctype=None, is_private=1, name="mcs-test.txt", field=None):
		doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": name,
				"content": content,
				"is_private": is_private,
				"attached_to_doctype": attached_to_doctype,
				"attached_to_name": "MCS-TEST-1" if attached_to_doctype else None,
				"attached_to_field": field,
			}
		).insert(ignore_permissions=True)
		return frappe.get_doc("File", doc.name)


class TestKeptLocalDoctypes(_CloudFileTestCase):
	"""Attachments that Frappe / ERPNext read back from the local disk are never uploaded."""

	def test_working_files_stay_local_without_any_site_config(self):
		self.assertEqual(controller.get_ignored_doctypes(), set(controller.ALWAYS_LOCAL_DOCTYPES))
		self.assertIn("Repost Item Valuation", controller.ALWAYS_LOCAL_DOCTYPES)
		self.assertIn("Prepared Report", controller.ALWAYS_LOCAL_DOCTYPES)

	def test_site_config_adds_to_the_built_in_list_and_cannot_drop_from_it(self):
		"""Regression: setting the key used to REPLACE the default, silently dropping Data Import."""
		with patch.dict(frappe.local.conf, {controller.CONF_KEY: ["Sales Invoice"]}):
			ignored = controller.get_ignored_doctypes()
		self.assertTrue({"Sales Invoice", "Data Import", "Repost Item Valuation"} <= ignored)
		with patch.dict(frappe.local.conf, {controller.CONF_KEY: "Purchase Invoice"}):
			self.assertIn("Purchase Invoice", controller.get_ignored_doctypes())

	def test_is_kept_local(self):
		self.assertTrue(controller.is_kept_local("Repost Item Valuation"))
		self.assertFalse(controller.is_kept_local("Sales Invoice"))
		self.assertFalse(controller.is_kept_local(None))

	def test_repost_data_file_stays_on_disk_and_round_trips_through_erpnext(self):
		"""The repost's working file was moved to the cloud, so ERPNext could not read it back
		and the GL step of every backdated stock repost failed with FileNotFoundError."""
		try:
			from erpnext.stock.stock_ledger import get_reposting_data
		except ImportError:
			self.skipTest("ERPNext is not installed")

		data = gzip.compress(b'{"affected_transactions": [["Sales Invoice", "SINV-1"]]}')
		file_doc = self._file(
			data, attached_to_doctype="Repost Item Valuation", name="riv.json.gz", field="reposting_data_file"
		)
		self.assertTrue(file_doc.file_url.startswith("/private/files/"))
		self.assertTrue(os.path.isfile(file_doc.get_full_path()))
		self.assertEqual(self.backend.objects, {})
		self.assertEqual(
			get_reposting_data(file_doc.file_url).affected_transactions, [["Sales Invoice", "SINV-1"]]
		)

	def test_site_config_doctype_is_kept_local_on_insert(self):
		with patch.dict(frappe.local.conf, {controller.CONF_KEY: ["Sales Invoice"]}):
			file_doc = self._file(b"invoice", attached_to_doctype="Sales Invoice")
		self.assertTrue(file_doc.file_url.startswith("/private/files/"))
		self.assertEqual(self.backend.objects, {})

	def test_ordinary_attachment_is_still_uploaded(self):
		file_doc = self._file(b"invoice", attached_to_doctype="Sales Invoice")
		self.assertTrue(
			file_doc.file_url.startswith("/api/method/multi_cloud_storage.controller.generate_file")
		)
		self.assertTrue(file_doc.content_hash.startswith(controller.CONTENT_HASH_PRIVATE))
		self.assertEqual(list(self.backend.objects.values()), [b"invoice"])


class TestCloudFileGetContent(_CloudFileTestCase):
	"""File.get_content() reads files this app moved to the cloud instead of opening a cloud URL as a path."""

	def test_file_extension_is_wired(self):
		self.assertIn(
			"multi_cloud_storage.overrides.file.CloudFile",
			frappe.get_hooks("extend_doctype_class").get("File", []),
		)

	def test_reads_a_private_cloud_file(self):
		file_doc = self._file("नमस्ते, hello", attached_to_doctype="Sales Invoice")
		self.assertIsInstance(file_doc, CloudFile)
		self.assertEqual(file_doc.get_content(), "नमस्ते, hello")

	def test_reads_a_public_cloud_file(self):
		file_doc = self._file("public text", attached_to_doctype="Sales Invoice", is_private=0)
		self.assertTrue(file_doc.file_url.startswith("https://public-bucket.s3.amazonaws.com/"))
		self.assertEqual(file_doc.get_content(), "public text")

	def test_binary_cloud_file_comes_back_as_bytes(self):
		data = gzip.compress(b"x" * 100)
		file_doc = self._file(data, attached_to_doctype="Sales Invoice", name="b.gz")
		self.assertEqual(file_doc.get_content(encodings=["utf-8"]), data)

	def test_local_files_are_read_from_disk_as_before(self):
		file_doc = self._file("local", attached_to_doctype="Data Import")
		self.assertTrue(file_doc.file_url.startswith("/private/files/"))
		self.assertEqual(file_doc.get_content(), "local")
		controller.requests.get.assert_not_called()

	def test_cloud_file_without_backend_raises_a_clear_error(self):
		file_doc = self._file(b"x", attached_to_doctype="Sales Invoice")
		with patch.object(controller, "get_backend", return_value=None):
			with self.assertRaises(frappe.ValidationError):
				file_doc.get_content()

	def test_download_failure_is_raised_not_swallowed(self):
		file_doc = self._file(b"x", attached_to_doctype="Sales Invoice")
		failing = SimpleNamespace(content=b"", raise_for_status=MagicMock(side_effect=RuntimeError("403")))
		with patch.object(controller.requests, "get", return_value=failing):
			with self.assertRaises(RuntimeError):
				file_doc.get_content()

	def test_md5_content_hash_of_local_file_is_not_mistaken_for_a_cloud_key(self):
		doc = frappe._dict(name="F", file_url="/private/files/a.txt", content_hash="0cc175b9c0f1b6a8")
		self.assertIsNone(controller.get_cloud_file_content(doc))
