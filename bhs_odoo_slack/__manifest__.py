# -*- coding: utf-8 -*-
{
    'name': 'Slack Connector',
    'version': '20.0.1.0.4',
    'author': 'Bac Ha Software',
    'website': 'https://bachasoftware.com',
    'maintainer': 'Bac Ha Software',
    'category': 'Extra Tools',
    'summary': "You can send to Slack email messages generated in odoo.",
    'description': "You can send to Slack email messages generated in odoo.",
    'depends': ['base_setup','mail'],
    # same models, res.users field and /slack route: cannot be installed together
    'excludes': ['bhs_odoo_x_slack_connector'],
    'data': [
        'views/slack_connector.xml',
        'views/slack_user_config.xml',
        'views/res_config_settings_views.xml',
        'security/ir.access.csv',
    ],
    'assets': {
        'web.assets_tests': [
            'bhs_odoo_slack/static/tests/tours/**/*',
        ],
    },
    'external_dependencies': {
        'python': ['slack-sdk', 'html-slacker'],
    },
    'images': ['static/description/banner.gif'],
    'installable': True,
    'application': True,
    'license': 'LGPL-3'
}