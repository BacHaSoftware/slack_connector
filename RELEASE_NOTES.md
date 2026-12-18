# Odoo 20 release notes

## 20.0.1.0.4

- Slack OAuth, notification delivery, settings, and user preferences work on Odoo 20.
- Incomplete connectors record delivery failure; inactive connectors are skipped. Scheduled messages send once.
- Slack text escaping prevents unwanted mentions. Long messages are split into Slack sized parts.

### Verification — 2026-12-18

| Edition | Result |
| --- | --- |
| CE without Website | 98 passed, 0 failed, 0 errors; fresh install and functional tests |
| EE without Website | 98 passed, 0 failed, 0 errors; fresh install and functional tests |
| CE with Website installed | 96 passed, 0 failed, 0 errors; fresh install and functional tests |
| EE with Website installed | 96 passed, 0 failed, 0 errors; fresh install and functional tests |

Suites use mocked Slack API calls and cover OAuth, delivery, access, settings, uninstall behavior, and browser tours.
