frappe.provide("frappe.ui");

frappe.ui.AddressAutocompleteDialog = class AddressAutocompleteDialog {
	constructor(opts) {
		this.title = opts?.title || __("New Address");
		this.link_doctype = opts?.link_doctype;
		this.link_name = opts?.link_name;
		this.after_insert = opts?.after_insert;
		this.session_token = frappe.utils.get_random(20);
		this.address = {};
		this.dialog = this._get_dialog();
	}

	_get_dialog() {
		// sourcery skip: inline-immediately-returned-variable
		const dialog = new frappe.ui.Dialog({
			title: this.title,
			fields: [
				{
					fieldname: "search",
					fieldtype: "Autocomplete",
					label: __("Search"),
					reqd: 1,
					get_query: () => ({
						query: "frappe.integrations.doctype.geolocation_settings.geolocation_settings.autocomplete",
						params: { session_token: this.session_token },
					}),
					onchange: async () => {
						this.address = {};
						this.address = await this.get_selected_address();
						// Disable "Create Address" button if mandatory fields are missing
						frappe.model.with_doctype("Address", () => {
							const address = this.address;
							const mandatory_fields = frappe
								.get_meta("Address")
								.fields.filter(
									(field) =>
										field.reqd &&
										!field.default &&
										field.fieldname !== "address_type"
								);
							const missing_fields = mandatory_fields.filter(
								(field) => !address[field.fieldname]
							);
							const is_valid = missing_fields.length === 0;
							if (is_valid) {
								dialog.enable_primary_action();
							} else {
								dialog.disable_primary_action();
							}
						});
					},
				},
			],
			primary_action_label: __("Create Address"),
			primary_action: () => {
				// Insert the address into the database
				dialog.hide();

				const address = this.parse_selected_value();
				address["doctype"] = "Address";
				address["links"] = [
					{
						link_doctype: this.link_doctype,
						link_name: this.link_name,
					},
				];
				frappe.db.insert(address).then((doc) => {
					this.after_insert && this.after_insert(doc);
				});
			},
			secondary_action_label: __("Edit Address in Form"),
			secondary_action: () => {
				// Open the address in the form view
				dialog.hide();

				const address = this.parse_selected_value();
				frappe.new_doc("Address", address);
			},
		});

		return dialog;
	}

	async get_selected_address() {
		const value = this.dialog.get_value("search");
		if (!value) return {};

		const selected = JSON.parse(value);
		if (!selected.place_id) return selected;

		// Providers like Google Places return only a place ID with each result
		const address = await frappe.xcall(
			"frappe.integrations.doctype.geolocation_settings.geolocation_settings.get_address",
			{ place_id: selected.place_id, session_token: this.session_token }
		);
		this.session_token = frappe.utils.get_random(20);
		return address;
	}

	parse_selected_value() {
		return { ...this.address };
	}

	show() {
		this.dialog.show();
	}
};
