import json

import requests

import frappe

ADDRESS_TYPES = ["street_address", "premise", "subpremise", "route"]
TIMEOUT = 4  # seconds: a slow provider holds a web worker for each keystroke


class GooglePlaces:
	"""Suggestions carry only a place ID. `get_address` reads the selected place's address.

	A session token sent with the suggestions and with `get_address` makes Google bill them as one session."""

	def __init__(self, api_key: str, lang: str | None = None, session_token: str | None = None):
		self.api_key = api_key
		self.lang = lang
		self.session_token = session_token
		self.base_url = "https://places.googleapis.com/v1"

	def autocomplete(
		self, query: str, country_code: str | None = None, prefer_country_code: str | None = None
	):
		body = {"input": query, "includedPrimaryTypes": ADDRESS_TYPES}
		if country_code:
			body["includedRegionCodes"] = [country_code.lower()]
		elif prefer_country_code:
			body["regionCode"] = prefer_country_code.lower()
		if self.lang:
			body["languageCode"] = self.lang
		if self.session_token:
			body["sessionToken"] = self.session_token

		response = requests.post(
			f"{self.base_url}/places:autocomplete",
			json=body,
			headers={"X-Goog-Api-Key": self.api_key},
			timeout=TIMEOUT,
		)
		response.raise_for_status()

		for suggestion in response.json().get("suggestions") or []:
			place = suggestion.get("placePrediction")
			if not place:
				continue

			parts = place.get("structuredFormat") or {}
			yield {
				"label": (parts.get("mainText") or {}).get("text") or place["text"]["text"],
				"description": (parts.get("secondaryText") or {}).get("text") or "",
				"value": json.dumps({"place_id": place["placeId"]}),
			}

	def get_address(self, place_id: str) -> dict:
		params = {}
		if self.lang:
			params["languageCode"] = self.lang
		if self.session_token:
			params["sessionToken"] = self.session_token

		response = requests.get(
			f"{self.base_url}/places/{requests.utils.quote(place_id, safe='')}",
			params=params,
			headers={"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": "addressComponents"},
			timeout=TIMEOUT,
		)
		response.raise_for_status()
		components = response.json().get("addressComponents") or []

		def part(*types: str, short: bool = False) -> str:
			for kind in types:
				for component in components:
					if kind in component.get("types", []):
						return component.get("shortText" if short else "longText") or ""
			return ""

		unit, number = part("subpremise"), part("street_number")
		city = part("locality", "postal_town", "administrative_area_level_2")
		suburb = part("sublocality_level_1", "sublocality", "neighborhood")
		house = f"{unit}/{number}" if unit and number else number
		return {
			"address_line1": " ".join(p for p in (house, part("route")) if p),
			"address_line2": suburb if suburb != city else "",
			"city": city,
			"state": part("administrative_area_level_1"),
			"pincode": part("postal_code"),
			"country": frappe.db.get_value("Country", {"code": part("country", short=True).lower()}) or "",
		}
