# Data report

Generated 2026-12-02T12:08:10+00:00 by `tb data report`.
Counts cover the alerts loaded into the SIEM. Labels come from the ground-truth
repository; see [labelling.md](labelling.md).

## Headline (primary labels)

| Scenario | Method | Alerts | Attack | Benign | Unlabelled | Attack % | Consistent | Span (UTC) |
|---|---|---:|---:|---:|---:|---:|---|---|
| russellmitchell | ait-event-v1 | 41,488 | 7,683 | 33,805 | 0 | 18.5% | yes | 2022-01-21 00:02 to 2022-01-24 23:39 |

## Secondary labelling methods

| Scenario | Method | Alerts | Attack | Benign | Unlabelled | Attack % | Consistent | Span (UTC) |
|---|---|---:|---:|---:|---:|---:|---|---|
| russellmitchell | ait-time-v1 | 41,488 | 8,537 | 32,951 | 0 | 20.6% | yes | 2022-01-21 00:02 to 2022-01-24 23:39 |

## russellmitchell

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 32,302 | 7,639 | 24,663 |
| suricata | 9,186 | 44 | 9,142 |

### By rule (top 25 of 26)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 9701 | Dovecot Authentication Success. | 14,436 | 0 | 14,436 |
| 86601 | Suricata: Alert - SURICATA TLS invalid handshake message | 9,186 | 44 | 9,142 |
| 20101 | IDS event. | 8,958 | 0 | 8,958 |
| 31101 | Web server 400 error code. | 7,105 | 7,068 | 37 |
| 52507 | ClamAV database update | 776 | 0 | 776 |
| 31151 | Multiple web server 400 error codes from same source ip. | 550 | 548 | 2 |
| 20152 | Multiple IDS alerts for same id. | 123 | 0 | 123 |
| 9705 | Dovecot Invalid User Login Attempt. | 91 | 0 | 91 |
| 20151 | Multiple IDS events from same source ip. | 51 | 0 | 51 |
| 20100 | First time this IDS alert is generated. | 47 | 0 | 47 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 31 | 7 | 24 |
| 2501 | syslog: User authentication failure. | 30 | 0 | 30 |
| 80730 | Auditd: SELinux permission check. | 24 | 0 | 24 |
| 5503 | PAM: User login failed. | 15 | 0 | 15 |
| 5501 | PAM: Login session opened. | 14 | 2 | 12 |
| 5502 | PAM: Login session closed. | 10 | 1 | 9 |
| 5706 | sshd: insecure connection attempt (scan). | 10 | 0 | 10 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 7 | 0 | 7 |
| 31516 | Suspicious URL access. | 6 | 6 | 0 |
| 5715 | sshd: authentication success. | 6 | 0 | 6 |
| 9751 | Dovecot brute force attack (multiple auth failures). | 5 | 0 | 5 |
| 31104 | Common web attack. | 2 | 2 | 0 |
| 5402 | Successful sudo to ROOT executed. | 2 | 2 | 0 |
| 30306 | Apache: Attempt to access forbidden directory index. | 1 | 1 | 0 |
| 31122 | Web server 500 error code (Internal Error). | 1 | 1 | 0 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| ids | 18,372 | 44 | 18,328 |
| dovecot | 14,532 | 0 | 14,532 |
| authentication_success | 14,457 | 3 | 14,454 |
| suricata | 9,186 | 44 | 9,142 |
| web | 7,696 | 7,633 | 63 |
| accesslog | 7,658 | 7,619 | 39 |
| attack | 7,113 | 7,076 | 37 |
| clamd | 776 | 0 | 776 |
| freshclam | 776 | 0 | 776 |
| virus | 776 | 0 | 776 |
| recon | 560 | 548 | 12 |
| web_scan | 550 | 548 | 2 |
| authentication_failed | 136 | 0 | 136 |
| invalid_login | 91 | 0 | 91 |
| syslog | 88 | 6 | 82 |
| fts | 47 | 0 | 47 |
| pam | 39 | 3 | 36 |
| access_denied | 32 | 8 | 24 |
| apache | 32 | 8 | 24 |
| access_control | 30 | 0 | 30 |
| audit | 24 | 0 | 24 |
| audit_selinux | 24 | 0 | 24 |
| sshd | 16 | 0 | 16 |
| appsec | 6 | 6 | 0 |
| authentication_failures | 5 | 0 | 5 |
| sudo | 2 | 2 | 0 |
| su | 1 | 1 | 0 |
| system_error | 1 | 1 | 0 |
