# Copyright (c) 2024, Frappe Technologies and Contributors
# See license.txt
import json
from unittest.mock import MagicMock, patch

import requests

import frappe
from frappe.integrations.doctype.geolocation_settings.geolocation_settings import autocomplete, get_address
from frappe.tests import IntegrationTestCase

PHOTON_RESPONSE = {
	"features": [
		{
			"properties": {
				"housenumber": "12",
				"street": "Queen Street",
				"district": "Auckland Central",
				"city": "Auckland",
				"state": "Auckland",
				"postcode": "1010",
				"countrycode": "NZ",
			}
		},
		{"properties": {"name": "Auckland", "type": "city", "countrycode": "NZ"}},
		{"properties": {"street": "Queen Street", "city": "Sydney", "countrycode": "AU"}},
	]
}

GOOGLE_AUTOCOMPLETE_RESPONSE = {
	"suggestions": [
		{
			"placePrediction": {
				"placeId": "place-1",
				"text": {"text": "12 Queen Street, Auckland"},
				"structuredFormat": {
					"mainText": {"text": "12 Queen Street"},
					"secondaryText": {"text": "Auckland Central, Auckland"},
				},
			}
		}
	]
}

GOOGLE_PLACE_RESPONSE = {
	"addressComponents": [
		{"types": ["street_number"], "longText": "12"},
		{"types": ["route"], "longText": "Queen Street"},
		{"types": ["sublocality_level_1", "sublocality"], "longText": "Auckland Central"},
		{"types": ["locality"], "longText": "Auckland"},
		{"types": ["administrative_area_level_1"], "longText": "Auckland"},
		{"types": ["postal_code"], "longText": "1010"},
		{"types": ["country"], "longText": "New Zealand", "shortText": "NZ"},
	]
}


def response(data: dict) -> MagicMock:
	mock = MagicMock()
	mock.json.return_value = data
	return mock


class TestGeolocationSettings(IntegrationTestCase):
	def setUp(self):
		frappe.cache.delete_keys("geolocation_settings:")
		self.settings = frappe.get_single("Geolocation Settings")
		self.settings.update(
			{
				"enable_address_autocompletion": 1,
				"provider": "Photon",
				"base_url": "",
				"api_key": "",
				"daily_limit": 0,
			}
		)
		self.settings.save()

	def tearDown(self):
		frappe.cache.delete_keys("geolocation_settings:")
		frappe.db.rollback()

	def configure(self, **values):
		self.settings.update(values)
		self.settings.save()

	@patch("frappe.integrations.doctype.geolocation_settings.providers.photon.requests.get")
	def test_photon(self, get):
		get.return_value = response(PHOTON_RESPONSE)
		country = frappe.db.get_value("Country", {"code": "nz"})

		results = autocomplete("12 Queen", country=country)

		self.assertEqual(len(results), 1)
		self.assertEqual(results[0]["label"], "12 Queen Street")
		self.assertEqual(results[0]["description"], f"Auckland Central, Auckland, 1010, {country}")
		self.assertEqual(
			json.loads(results[0]["value"]),
			{
				"address_line1": "12 Queen Street",
				"address_line2": "Auckland Central",
				"city": "Auckland",
				"state": "Auckland",
				"pincode": "1010",
				"country": country,
			},
		)
		self.assertTrue(get.call_args.args[0].startswith("https://photon.komoot.io/api/"))
		self.assertIn(("countrycode", "nz"), get.call_args.kwargs["params"])

	@patch("frappe.integrations.doctype.geolocation_settings.providers.photon.requests.get")
	def test_results_are_cached(self, get):
		get.return_value = response(PHOTON_RESPONSE)

		first = autocomplete("12 Queen")
		second = autocomplete("12 queen ")

		self.assertEqual(first, second)
		self.assertEqual(get.call_count, 1)

	@patch("frappe.integrations.doctype.geolocation_settings.providers.photon.requests.get")
	def test_daily_limit(self, get):
		get.return_value = response(PHOTON_RESPONSE)
		self.configure(daily_limit=1)

		self.assertTrue(autocomplete("12 Queen"))
		self.assertEqual(autocomplete("14 Queen"), [])
		self.assertTrue(autocomplete("12 Queen"))
		self.assertEqual(get.call_count, 1)

	@patch("frappe.integrations.doctype.geolocation_settings.providers.photon.requests.get")
	def test_short_text_is_not_sent(self, get):
		self.assertEqual(autocomplete("12"), [])
		self.assertEqual(autocomplete("   "), [])
		get.assert_not_called()

	@patch("frappe.integrations.doctype.geolocation_settings.providers.photon.requests.get")
	def test_provider_errors(self, get):
		get.side_effect = requests.ConnectionError("https://photon.komoot.io/api/?q=12+Queen")

		self.assertRaises(frappe.ValidationError, autocomplete, "12 Queen")
		log = frappe.get_last_doc("Error Log", filters={"method": "Address autocomplete failed"})
		self.assertNotIn("photon.komoot.io", log.error)

	def test_api_key_is_required(self):
		self.settings.provider = "Google Places"
		self.settings.api_key = ""
		self.settings.daily_limit = 100
		self.assertRaises(frappe.MandatoryError, self.settings.save)

	def test_google_needs_a_daily_limit(self):
		self.settings.provider = "Google Places"
		self.settings.api_key = "test-key"
		self.settings.daily_limit = 0
		self.assertRaises(frappe.MandatoryError, self.settings.save)

	def test_disabled(self):
		self.configure(enable_address_autocompletion=0)

		self.assertEqual(autocomplete("12 Queen"), [])
		self.assertRaises(frappe.ValidationError, get_address, "place-1")

	@patch("frappe.integrations.doctype.geolocation_settings.providers.google_places.requests.get")
	@patch("frappe.integrations.doctype.geolocation_settings.providers.google_places.requests.post")
	def test_google_places(self, post, get):
		post.return_value = response(GOOGLE_AUTOCOMPLETE_RESPONSE)
		get.return_value = response(GOOGLE_PLACE_RESPONSE)
		self.configure(provider="Google Places", api_key="test-key", daily_limit=100)
		country = frappe.db.get_value("Country", {"code": "nz"})

		results = autocomplete("12 Queen", country=country, session_token="session-1")

		self.assertEqual(results[0]["label"], "12 Queen Street")
		self.assertEqual(results[0]["description"], "Auckland Central, Auckland")
		self.assertEqual(json.loads(results[0]["value"]), {"place_id": "place-1"})
		body = post.call_args.kwargs["json"]
		self.assertEqual(body["includedRegionCodes"], ["nz"])
		self.assertEqual(body["sessionToken"], "session-1")
		self.assertEqual(post.call_args.kwargs["headers"]["X-Goog-Api-Key"], "test-key")

		address = get_address("place-1", session_token="session-1")

		self.assertEqual(
			address,
			{
				"address_line1": "12 Queen Street",
				"address_line2": "Auckland Central",
				"city": "Auckland",
				"state": "Auckland",
				"pincode": "1010",
				"country": country,
			},
		)
		self.assertEqual(get.call_args.kwargs["params"]["sessionToken"], "session-1")

		# Google's terms allow keeping only place IDs: each lookup asks Google again
		autocomplete("12 Queen", country=country, session_token="session-1")
		get_address("place-1", session_token="session-1")
		self.assertEqual((post.call_count, get.call_count), (2, 2))

	@patch("frappe.integrations.doctype.geolocation_settings.providers.google_places.requests.post")
	def test_google_places_prefers_a_country(self, post):
		post.return_value = response(GOOGLE_AUTOCOMPLETE_RESPONSE)
		self.configure(provider="Google Places", api_key="test-key", daily_limit=100)
		country = frappe.db.get_value("Country", {"code": "nz"})

		autocomplete("12 Queen", prefer_country=country)

		body = post.call_args.kwargs["json"]
		self.assertEqual(body["regionCode"], "nz")
		self.assertNotIn("includedRegionCodes", body)

		autocomplete("12 Queen", country=country, prefer_country=country)

		body = post.call_args.kwargs["json"]
		self.assertEqual(body["includedRegionCodes"], ["nz"])
		self.assertNotIn("regionCode", body)

	@patch("frappe.integrations.doctype.geolocation_settings.providers.photon.requests.get")
	def test_get_address_needs_place_ids(self, get):
		self.assertRaises(frappe.ValidationError, get_address, "place-1")
		get.assert_not_called()
