import json

import requests

import frappe

PUBLIC_SERVER = "https://photon.komoot.io"
LANGUAGES = ("de", "en", "fr")
TIMEOUT = 4  # seconds: a slow provider holds a web worker for each keystroke


class Photon:
	def __init__(self, base_url: str | None, referer: str, lang: str | None = None):
		self.base_url = (base_url or PUBLIC_SERVER).rstrip("/")
		self.referer = referer
		self.lang = lang if lang in LANGUAGES else None

	def autocomplete(
		self, query: str, country_code: str | None = None, prefer_country_code: str | None = None
	):
		params = [("q", query), ("limit", 10), ("layer", "house"), ("layer", "street")]
		if self.lang:
			params.append(("lang", self.lang))
		if country_code:
			params.append(("countrycode", country_code))

		response = requests.get(
			f"{self.base_url}/api/",
			params=params,
			headers={"Referer": self.referer, "User-Agent": f"Frappe ({self.referer})"},
			timeout=TIMEOUT,
		)
		response.raise_for_status()

		seen = set()
		for feature in response.json().get("features") or []:
			place = feature.get("properties") or {}
			if country_code and (place.get("countrycode") or "").lower() != country_code.lower():
				continue

			address = get_address(place)
			if not address:
				continue

			description = ", ".join(
				part
				for part in (
					address["address_line2"],
					address["city"],
					address["pincode"],
					address["country"],
				)
				if part
			)
			if (address["address_line1"], description) in seen:
				continue

			seen.add((address["address_line1"], description))
			yield {
				"label": address["address_line1"],
				"description": description,
				"value": json.dumps(address),
			}


def get_address(place: dict) -> dict | None:
	street = place.get("street") or (place.get("name") if place.get("type") == "street" else None)
	if not street:
		return None

	city = place.get("city") or place.get("town") or place.get("village") or place.get("county")
	suburb = place.get("district") or place.get("locality")
	return {
		"address_line1": " ".join(part for part in (place.get("housenumber"), street) if part),
		"address_line2": suburb if suburb and suburb != city else "",
		"city": city or suburb or "",
		"state": place.get("state") or "",
		"pincode": place.get("postcode") or "",
		"country": frappe.db.get_value("Country", {"code": (place.get("countrycode") or "").lower()}) or "",
	}
