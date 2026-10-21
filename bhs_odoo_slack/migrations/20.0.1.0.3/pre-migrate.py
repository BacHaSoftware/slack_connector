# -*- coding: utf-8 -*-
from odoo.tools.sql import column_exists


def migrate(cr, version):
    # website makes ir_ui_view.visibility NOT NULL, but this module loads before website on an
    # update: the new connector form view would be inserted without it. Same default as website.
    if column_exists(cr, 'ir_ui_view', 'visibility'):
        cr.execute("ALTER TABLE ir_ui_view ALTER COLUMN visibility SET DEFAULT 'public'")
