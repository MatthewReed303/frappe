# Copyright (c) 2024, Frappe Technologies and contributors
# For license information, please see license.txt

import hashlib

import requests

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_url, nowdate

from .providers.geoapify import Geoapify
from .providers.google_places import GooglePlaces
from .providers.here import Here
from .providers.nomatim import Nomatim
from .providers.photon import Photon

CACHE_SECONDS = 24 * 60 * 60
MIN_LENGTH = 3


class GeolocationSettings(Document):
	_DOCTYPE_NAME = "Geolocation Settings"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		api_key: DF.Password | None
		base_url: DF.Data | None
		daily_limit: DF.Int
		enable_address_autocompletion: DF.Check
		provider: DF.Literal["Geoapify", "Nomatim", "HERE", "Photon", "Google Places"]
	# end: auto-generated types

	def validate(self):
		if not self.enable_address_autocompletion:
			return

		required = ["provider"]
		if self.provider in ("Geoapify", "HERE", "Google Places"):
			required.append("api_key")
		elif self.provider == "Nomatim":
			required.append("base_url")
		if self.provider == "Google Places":
			# every Google request is billed
			required.append("daily_limit")

		for fieldname in required:
			if not self.get(fieldname):
				frappe.throw(
					_("{0} is required").format(frappe.bold(_(self.meta.get_label(fieldname)))),
					frappe.MandatoryError,
				)

	def get_provider(self, session_token: str | None = None):
		if self.provider == "Geoapify":
			return Geoapify(self.get_password("api_key"), frappe.local.lang)
		if self.provider == "Nomatim":
			return Nomatim(base_url=self.base_url, referer=get_url(), lang=frappe.local.lang)
		if self.provider == "HERE":
			return Here(self.get_password("api_key"), frappe.local.lang)
		if self.provider == "Photon":
			return Photon(base_url=self.base_url, referer=get_url(), lang=frappe.local.lang)
		if self.provider == "Google Places":
			return GooglePlaces(self.get_password("api_key"), frappe.local.lang, session_token)

		frappe.throw(_("This geolocation provider is not supported yet."))

	def may_cache(self) -> bool:
		"""Google's terms allow keeping only place IDs, so its results aren't cached."""
		return self.provider != "Google Places"

	def cache_key(self, *parts) -> str:
		key = "|".join(str(part) for part in (self.provider, self.base_url, frappe.local.lang, *parts))
		return "geolocation_settings:" + hashlib.sha1(key.encode()).hexdigest()

	def within_daily_limit(self) -> bool:
		"""Count a request to the provider. False once the day's `daily_limit` is used up."""
		if not self.daily_limit:
			return True

		key = frappe.cache.make_key(f"geolocation_settings:requests:{nowdate()}")
		count = frappe.cache.incrby(key, 1)
		if count == 1:
			frappe.cache.expire(key, 2 * CACHE_SECONDS)
		return count <= self.daily_limit


@frappe.whitelist()
def autocomplete(
	txt: str, country: str | None = None, session_token: str | None = None, prefer_country: str | None = None
) -> list[dict]:
	"""Addresses matching `txt`, in `country` (a Country) when given. Without `country`, providers that
	support it rank addresses in `prefer_country` first.

	Each result has a `label`, a `description` and a `value`: a JSON address, or a JSON `place_id` to
	pass to `get_address`."""
	txt = (txt or "").strip()[:200]
	if len(txt) < MIN_LENGTH:
		return []

	settings = frappe.get_single("Geolocation Settings")
	if not settings.enable_address_autocompletion:
		return []

	country_code = frappe.db.get_value("Country", country, "code") if country else None
	prefer_code = None
	if prefer_country and not country_code:
		prefer_code = frappe.db.get_value("Country", prefer_country, "code")
	key = settings.cache_key("autocomplete", txt.lower(), country_code, prefer_code)
	results = frappe.cache.get_value(key) if settings.may_cache() else None
	if results is not None:
		return results

	if not settings.within_daily_limit():
		return []

	provider = settings.get_provider(session_token)
	results = call_provider(lambda: list(provider.autocomplete(txt, country_code, prefer_code)))
	if settings.may_cache():
		frappe.cache.set_value(key, results, expires_in_sec=CACHE_SECONDS)
	return results


@frappe.whitelist()
def get_address(place_id: str, session_token: str | None = None) -> dict:
	"""The address of a result whose `value` is a `place_id`."""
	settings = frappe.get_single("Geolocation Settings")
	if not settings.enable_address_autocompletion:
		frappe.throw(_("Address autocompletion is disabled in Geolocation Settings."))

	provider = settings.get_provider(session_token)
	if not hasattr(provider, "get_address"):
		frappe.throw(_("The results of {0} already contain their address.").format(settings.provider))

	key = settings.cache_key("address", place_id)
	address = frappe.cache.get_value(key) if settings.may_cache() else None
	if address is not None:
		return address

	if not settings.within_daily_limit():
		frappe.throw(_("The daily limit of address lookups is reached. Please enter the address manually."))

	address = call_provider(lambda: provider.get_address(place_id))
	if settings.may_cache():
		frappe.cache.set_value(key, address, expires_in_sec=CACHE_SECONDS)
	return address


def call_provider(request):
	try:
		return request()
	except (KeyError, TypeError, ValueError):
		# a reply the provider changed the shape of
		frappe.log_error(title="Address autocomplete failed")
		raise frappe.ValidationError(_("Address autocomplete failed")) from None
	except requests.RequestException as e:
		# the exception text carries the provider URL, which includes the API key
		status = getattr(e.response, "status_code", None)
		frappe.log_error(title="Address autocomplete failed", message=f"{type(e).__name__} (status {status})")
		raise frappe.ValidationError(_("Address autocomplete failed")) from None
