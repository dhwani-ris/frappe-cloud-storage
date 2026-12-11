# Copyright (c) 2026, Bhushan Barbuddhe and contributors
# For license information, please see license.txt

from frappe.core.doctype.file.file import FILE_ENCODING_OPTIONS

from multi_cloud_storage import controller

"""File extension (hooks.extend_doctype_class): read the content of files kept in the cloud.

Frappe's File.get_content() opens ``file_url`` as a path on the local disk. After this app has
moved a file, that URL is ``/api/method/multi_cloud_storage.controller.generate_file?...`` (private)
or the bucket's public URL, so every reader of an uploaded attachment (bulk uploads, imports,
custom code) failed with FileNotFoundError. This downloads the bytes from the cloud instead and
decodes them exactly as Frappe does for local files. Local files are untouched.

Writers that rewrite an attachment in place (open(File.get_full_path(), "wb"), as Repost Item
Valuation does) cannot be served from the cloud; their doctypes are in
``controller.ALWAYS_LOCAL_DOCTYPES`` so their files never leave the disk.
"""


class CloudFile:
	def get_content(self, encodings=None) -> bytes | str:
		if self.is_folder or self.get("content"):
			return super().get_content(encodings)
		content = controller.get_cloud_file_content(self)
		if content is None:
			return super().get_content(encodings)
		self._content = _decode(content, encodings)
		return self._content


def _decode(content: bytes, encodings=None) -> bytes | str:
	"""Same rule as File.get_content(): first encoding that decodes, else the raw bytes."""
	for encoding in encodings if encodings is not None else FILE_ENCODING_OPTIONS:
		try:
			return content.decode(encoding)
		except UnicodeDecodeError:
			continue
	return content
