import { registry } from "@web/core/registry";

/**
 * 1) The administrator fills the Slack app credentials in the General Settings and saves.
 * The stored values are checked on the Python side (tests/test_functional_ui.py).
 */
registry.category("web_tour.tours").add("bhs_slk_settings_tour", {
    steps: () => [
        {
            content: "Slack block of the module",
            trigger: ".settings h2:contains(Slack integration config)",
        },
        {
            content: "Slack Client ID",
            trigger: ".o_field_widget[name=slack_client_id] input",
            run: "edit 123.tour",
        },
        {
            content: "Slack Client Secret",
            trigger: ".o_field_widget[name=slack_client_secret] input",
            run: "edit tour-secret",
        },
        {
            content: "Save settings (after saving, core reloads the whole page)",
            trigger: ".o_form_button_save",
            run: "click",
            expectUnloadPage: true,
        },
        {
            content: "Settings reloaded with the saved value",
            trigger: ".o_field_widget[name=slack_client_id] input:value(123.tour)",
        },
    ],
});

/**
 * 2) An internal user adds his own Slack member ID and chooses "Handle by Slack" in his preferences.
 */
registry.category("web_tour.tours").add("bhs_slk_preferences_tour", {
    steps: () => [
        {
            content: "Open user account menu",
            trigger: ".o_user_menu",
            run: "click",
        },
        {
            content: "Open preferences",
            trigger: "[data-menu=preferences]",
            run: "click",
        },
        {
            content: "Handle notifications by Slack",
            trigger: '.modal div[name="notification_type"] input[data-value="slack"]',
            run: "click",
        },
        {
            content: "Add a Slack config line",
            trigger: ".modal div[name=slack_user_config] .o_field_x2many_list_row_add button:contains(Add a line)",
            run: "click",
        },
        {
            content: "Choose the workspace connector",
            trigger: ".modal div[name=slack_user_config] .o_data_row div[name=slack_connector] input",
            run: "edit Tour workspace",
        },
        {
            content: "Select it in the autocomplete",
            trigger: ".o-autocomplete--dropdown-item:contains(Slack: Tour workspace)",
            run: "click",
        },
        {
            content: "Slack member ID",
            trigger: ".modal div[name=slack_user_config] .o_data_row div[name=member_id] input",
            run: "edit U_TOUR",
        },
        {
            content: "Save the preferences",
            trigger: '.modal button[name="preference_save"]',
            run: "click",
        },
        {
            content: "Wait until the modal is closed",
            trigger: "body:not(.modal-open):not(:has(.o_form_dirty))",
        },
    ],
});
