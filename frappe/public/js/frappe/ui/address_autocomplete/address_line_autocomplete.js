frappe.provide("frappe.ui");

const AUTOCOMPLETE_METHOD =
	"frappe.integrations.doctype.geolocation_settings.geolocation_settings.autocomplete";
const GET_ADDRESS_METHOD =
	"frappe.integrations.doctype.geolocation_settings.geolocation_settings.get_address";

// Suggests addresses while Address Line 1 of a form is typed, and fills the other address fields
// from the selected one.
frappe.ui.AddressLineAutocomplete = class AddressLineAutocomplete {
	constructor(frm) {
		this.frm = frm;
		this.input = frm.fields_dict.address_line1.$input;
		this.results = [];
		this.session_token = frappe.utils.get_random(20);
		this.awesomplete = new Awesomplete(this.input.get(0), {
			minChars: 0,
			maxItems: 10,
			autoFirst: true,
			sort: false,
			filter: () => true,
			replace: () => {},
			item: (item) => {
				const result = this.results[item.value];
				return $(`<li><div>
					<strong>${frappe.utils.escape_html(result.label)}</strong>
					<div class="small text-muted">${frappe.utils.escape_html(result.description || "")}</div>
				</div></li>`).get(0);
			},
		});

		this.input.on(
			"input",
			frappe.utils.debounce(() => this.suggest(), 300)
		);
		this.input.on("awesomplete-selectcomplete", (event) =>
			this.select(event.originalEvent.text.value)
		);
	}

	async suggest() {
		const txt = (this.input.val() || "").trim();
		if (txt.length < 3) return;

		const results = await frappe.xcall(AUTOCOMPLETE_METHOD, {
			txt,
			country: this.frm.doc.country,
			session_token: this.session_token,
		});
		if (txt !== (this.input.val() || "").trim()) return;

		this.results = results || [];
		this.awesomplete.list = this.results.map((result, index) => ({
			label: result.label,
			value: index,
		}));
		this.awesomplete.evaluate();
	}

	async select(index) {
		const result = this.results[index];
		if (!result) return;

		let address = JSON.parse(result.value);
		if (address.place_id) {
			address = await frappe.xcall(GET_ADDRESS_METHOD, {
				place_id: address.place_id,
				session_token: this.session_token,
			});
			this.session_token = frappe.utils.get_random(20);
		}

		const values = {};
		for (const fieldname of [
			"address_line1",
			"address_line2",
			"city",
			"state",
			"pincode",
			"country",
		]) {
			// a field the new address doesn't have is cleared, not left from an earlier pick
			if (address[fieldname] || fieldname !== "country") values[fieldname] = address[fieldname] || "";
		}
		await this.frm.set_value(values);
	}
};
