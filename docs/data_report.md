# Data report

Generated 2026-12-02T18:53:07+00:00 by `tb data report`.
Counts cover the alerts loaded into the SIEM. Labels come from the ground-truth
repository; see [labelling.md](labelling.md).

## Headline (primary labels)

| Scenario | Method | Alerts | Attack | Benign | Unlabelled | Attack % | Consistent | Span (UTC) |
|---|---|---:|---:|---:|---:|---:|---|---|
| russellmitchell | ait-event-v1 | 41,488 | 7,683 | 33,805 | 0 | 18.5% | yes | 2022-01-21 00:02 to 2022-01-24 23:39 |
| fox | ait-event-v1 | 462,523 | 410,642 | 51,881 | 0 | 88.8% | yes | 2022-01-15 02:32 to 2022-01-19 23:55 |
| harrison | ait-event-v1 | 583,754 | 462,612 | 121,142 | 0 | 79.2% | yes | 2022-02-04 00:00 to 2022-02-08 23:47 |
| santos | ait-event-v1 | 126,513 | 33,473 | 93,040 | 0 | 26.5% | yes | 2022-01-14 00:00 to 2022-01-17 22:38 |
| shaw | ait-event-v1 | 68,539 | 5,198 | 63,341 | 0 | 7.6% | yes | 2022-01-25 00:06 to 2022-01-30 23:31 |
| wardbeck | ait-event-v1 | 88,204 | 5,239 | 82,965 | 0 | 5.9% | yes | 2022-01-19 00:38 to 2022-01-23 23:31 |
| wheeler | ait-event-v1 | 603,939 | 419,331 | 184,608 | 0 | 69.4% | yes | 2022-01-26 00:25 to 2022-01-30 23:31 |
| wilson | ait-event-v1 | 625,303 | 426,958 | 198,345 | 0 | 68.3% | yes | 2022-02-03 00:45 to 2022-02-08 23:47 |

## Secondary labelling methods

| Scenario | Method | Alerts | Attack | Benign | Unlabelled | Attack % | Consistent | Span (UTC) |
|---|---|---:|---:|---:|---:|---:|---|---|
| russellmitchell | ait-time-v1 | 41,488 | 8,537 | 32,951 | 0 | 20.6% | yes | 2022-01-21 00:02 to 2022-01-24 23:39 |
| fox | ait-time-v1 | 462,523 | 412,240 | 50,283 | 0 | 89.1% | yes | 2022-01-15 02:32 to 2022-01-19 23:55 |
| harrison | ait-time-v1 | 583,754 | 421,980 | 161,774 | 0 | 72.3% | yes | 2022-02-04 00:00 to 2022-02-08 23:47 |
| santos | ait-time-v1 | 126,513 | 9,569 | 116,944 | 0 | 7.6% | yes | 2022-01-14 00:00 to 2022-01-17 22:38 |
| shaw | ait-time-v1 | 68,539 | 5,966 | 62,573 | 0 | 8.7% | yes | 2022-01-25 00:06 to 2022-01-30 23:31 |
| wardbeck | ait-time-v1 | 88,204 | 6,069 | 82,135 | 0 | 6.9% | yes | 2022-01-19 00:38 to 2022-01-23 23:31 |
| wheeler | ait-time-v1 | 603,939 | 420,981 | 182,958 | 0 | 69.7% | yes | 2022-01-26 00:25 to 2022-01-30 23:31 |
| wilson | ait-time-v1 | 625,303 | 432,182 | 193,121 | 0 | 69.1% | yes | 2022-02-03 00:45 to 2022-02-08 23:47 |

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

## fox

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 451,439 | 410,608 | 40,831 |
| suricata | 11,084 | 34 | 11,050 |

### By rule (top 25 of 29)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 31101 | Web server 400 error code. | 380,062 | 380,023 | 39 |
| 31151 | Multiple web server 400 error codes from same source ip. | 29,285 | 29,283 | 2 |
| 9701 | Dovecot Authentication Success. | 27,942 | 0 | 27,942 |
| 86601 | Suricata: Alert - SURICATA TLS invalid handshake message | 11,084 | 34 | 11,050 |
| 20101 | IDS event. | 10,759 | 0 | 10,759 |
| 52507 | ClamAV database update | 1,180 | 0 | 1,180 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 575 | 551 | 24 |
| 31516 | Suspicious URL access. | 462 | 462 | 0 |
| 9705 | Dovecot Invalid User Login Attempt. | 192 | 0 | 192 |
| 31104 | Common web attack. | 182 | 182 | 0 |
| 20152 | Multiple IDS alerts for same id. | 181 | 0 | 181 |
| 5503 | PAM: User login failed. | 178 | 0 | 178 |
| 30306 | Apache: Attempt to access forbidden directory index. | 83 | 83 | 0 |
| 20151 | Multiple IDS events from same source ip. | 76 | 0 | 76 |
| 20100 | First time this IDS alert is generated. | 48 | 0 | 48 |
| 2501 | syslog: User authentication failure. | 42 | 0 | 42 |
| 31122 | Web server 500 error code (Internal Error). | 30 | 14 | 16 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 30 | 0 | 30 |
| 80730 | Auditd: SELinux permission check. | 24 | 0 | 24 |
| 5501 | PAM: Login session opened. | 23 | 4 | 19 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 20 | 0 | 20 |
| 5502 | PAM: Login session closed. | 17 | 2 | 15 |
| 5551 | PAM: Multiple failed logins in a small period of time. | 17 | 0 | 17 |
| 9751 | Dovecot brute force attack (multiple auth failures). | 9 | 0 | 9 |
| 5715 | sshd: authentication success. | 8 | 0 | 8 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| web | 410,709 | 410,598 | 111 |
| accesslog | 409,559 | 409,502 | 57 |
| attack | 380,736 | 380,667 | 69 |
| recon | 29,292 | 29,283 | 9 |
| web_scan | 29,285 | 29,283 | 2 |
| dovecot | 28,143 | 0 | 28,143 |
| authentication_success | 27,974 | 5 | 27,969 |
| ids | 22,168 | 34 | 22,134 |
| suricata | 11,084 | 34 | 11,050 |
| clamd | 1,180 | 0 | 1,180 |
| freshclam | 1,180 | 0 | 1,180 |
| virus | 1,180 | 0 | 1,180 |
| access_denied | 658 | 634 | 24 |
| apache | 658 | 634 | 24 |
| appsec | 492 | 462 | 30 |
| authentication_failed | 412 | 0 | 412 |
| syslog | 299 | 10 | 289 |
| pam | 235 | 6 | 229 |
| invalid_login | 192 | 0 | 192 |
| fts | 48 | 0 | 48 |
| access_control | 42 | 0 | 42 |
| system_error | 30 | 14 | 16 |
| authentication_failures | 26 | 0 | 26 |
| audit | 24 | 0 | 24 |
| audit_selinux | 24 | 0 | 24 |
| sshd | 15 | 0 | 15 |
| sudo | 6 | 3 | 3 |
| su | 1 | 1 | 0 |

## harrison

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 516,370 | 415,409 | 100,961 |
| suricata | 67,384 | 47,203 | 20,181 |

### By rule (top 25 of 29)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 31101 | Web server 400 error code. | 384,489 | 384,473 | 16 |
| 86601 | Suricata: Alert - SURICATA TLS invalid handshake message | 67,384 | 47,203 | 20,181 |
| 20101 | IDS event. | 63,862 | 0 | 63,862 |
| 9701 | Dovecot Authentication Success. | 32,238 | 0 | 32,238 |
| 31151 | Multiple web server 400 error codes from same source ip. | 29,619 | 29,619 | 0 |
| 20152 | Multiple IDS alerts for same id. | 2,629 | 0 | 2,629 |
| 52507 | ClamAV database update | 968 | 0 | 968 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 627 | 0 | 627 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 569 | 557 | 12 |
| 31516 | Suspicious URL access. | 467 | 467 | 0 |
| 20151 | Multiple IDS events from same source ip. | 218 | 0 | 218 |
| 31104 | Common web attack. | 184 | 184 | 0 |
| 9705 | Dovecot Invalid User Login Attempt. | 107 | 0 | 107 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 90 | 0 | 90 |
| 30306 | Apache: Attempt to access forbidden directory index. | 84 | 84 | 0 |
| 20100 | First time this IDS alert is generated. | 72 | 0 | 72 |
| 2501 | syslog: User authentication failure. | 58 | 0 | 58 |
| 5503 | PAM: User login failed. | 52 | 0 | 52 |
| 31122 | Web server 500 error code (Internal Error). | 12 | 12 | 0 |
| 5501 | PAM: Login session opened. | 5 | 5 | 0 |
| 80730 | Auditd: SELinux permission check. | 4 | 0 | 4 |
| 20161 | Multiple IDS events from same source ip (ignoring now this srcip and id). | 3 | 0 | 3 |
| 5402 | Successful sudo to ROOT executed. | 3 | 3 | 0 |
| 5502 | PAM: Login session closed. | 3 | 3 | 0 |
| 5551 | PAM: Multiple failed logins in a small period of time. | 2 | 0 | 2 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| web | 415,514 | 415,396 | 118 |
| accesslog | 414,304 | 414,288 | 16 |
| attack | 385,230 | 385,124 | 106 |
| ids | 134,795 | 47,203 | 87,592 |
| suricata | 67,384 | 47,203 | 20,181 |
| dovecot | 32,346 | 0 | 32,346 |
| authentication_success | 32,244 | 6 | 32,238 |
| recon | 29,621 | 29,619 | 2 |
| web_scan | 29,619 | 29,619 | 0 |
| clamd | 968 | 0 | 968 |
| freshclam | 968 | 0 | 968 |
| virus | 968 | 0 | 968 |
| access_denied | 653 | 641 | 12 |
| apache | 653 | 641 | 12 |
| appsec | 557 | 467 | 90 |
| authentication_failed | 217 | 0 | 217 |
| syslog | 127 | 13 | 114 |
| invalid_login | 107 | 0 | 107 |
| fts | 72 | 0 | 72 |
| pam | 62 | 8 | 54 |
| access_control | 58 | 0 | 58 |
| system_error | 12 | 12 | 0 |
| audit | 4 | 0 | 4 |
| audit_selinux | 4 | 0 | 4 |
| sudo | 4 | 4 | 0 |
| authentication_failures | 3 | 0 | 3 |
| sshd | 2 | 0 | 2 |
| su | 1 | 1 | 0 |

## santos

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 82,401 | 7,739 | 74,662 |
| suricata | 44,112 | 25,734 | 18,378 |

### By rule (top 25 of 29)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 86601 | Suricata: Alert - SURICATA TLS invalid record/traffic | 44,112 | 25,734 | 18,378 |
| 20101 | IDS event. | 42,007 | 0 | 42,007 |
| 9701 | Dovecot Authentication Success. | 29,547 | 0 | 29,547 |
| 31101 | Web server 400 error code. | 7,163 | 7,155 | 8 |
| 20152 | Multiple IDS alerts for same id. | 1,470 | 0 | 1,470 |
| 52507 | ClamAV database update | 760 | 0 | 760 |
| 31151 | Multiple web server 400 error codes from same source ip. | 551 | 550 | 1 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 339 | 0 | 339 |
| 20151 | Multiple IDS events from same source ip. | 194 | 0 | 194 |
| 9705 | Dovecot Invalid User Login Attempt. | 96 | 0 | 96 |
| 20100 | First time this IDS alert is generated. | 94 | 0 | 94 |
| 2501 | syslog: User authentication failure. | 60 | 0 | 60 |
| 5503 | PAM: User login failed. | 37 | 0 | 37 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 16 | 0 | 16 |
| 31516 | Suspicious URL access. | 12 | 12 | 0 |
| 5501 | PAM: Login session opened. | 9 | 4 | 5 |
| 20161 | Multiple IDS events from same source ip (ignoring now this srcip and id). | 8 | 0 | 8 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 7 | 7 | 0 |
| 5502 | PAM: Login session closed. | 7 | 2 | 5 |
| 5706 | sshd: insecure connection attempt (scan). | 5 | 0 | 5 |
| 31122 | Web server 500 error code (Internal Error). | 4 | 2 | 2 |
| 80730 | Auditd: SELinux permission check. | 4 | 0 | 4 |
| 31104 | Common web attack. | 2 | 2 | 0 |
| 5402 | Successful sudo to ROOT executed. | 2 | 2 | 0 |
| 5403 | First time user executed sudo. | 2 | 1 | 1 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| ids | 88,224 | 25,734 | 62,490 |
| suricata | 44,112 | 25,734 | 18,378 |
| dovecot | 29,643 | 0 | 29,643 |
| authentication_success | 29,559 | 5 | 29,554 |
| web | 7,756 | 7,729 | 27 |
| accesslog | 7,720 | 7,709 | 11 |
| attack | 7,193 | 7,169 | 24 |
| clamd | 760 | 0 | 760 |
| freshclam | 760 | 0 | 760 |
| virus | 760 | 0 | 760 |
| recon | 556 | 550 | 6 |
| web_scan | 551 | 550 | 1 |
| authentication_failed | 193 | 0 | 193 |
| syslog | 126 | 10 | 116 |
| invalid_login | 96 | 0 | 96 |
| fts | 94 | 0 | 94 |
| access_control | 60 | 0 | 60 |
| pam | 54 | 6 | 48 |
| appsec | 28 | 12 | 16 |
| access_denied | 8 | 8 | 0 |
| apache | 8 | 8 | 0 |
| sshd | 7 | 0 | 7 |
| audit | 4 | 0 | 4 |
| audit_selinux | 4 | 0 | 4 |
| sudo | 4 | 3 | 1 |
| system_error | 4 | 2 | 2 |
| authentication_failures | 1 | 0 | 1 |
| su | 1 | 1 | 0 |

## shaw

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 51,847 | 5,198 | 46,649 |
| suricata | 16,692 | 0 | 16,692 |

### By rule (top 25 of 30)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 9701 | Dovecot Authentication Success. | 28,080 | 0 | 28,080 |
| 86601 | Suricata: Alert - SURICATA TLS invalid handshake message | 16,692 | 0 | 16,692 |
| 20101 | IDS event. | 16,269 | 0 | 16,269 |
| 31101 | Web server 400 error code. | 4,860 | 4,796 | 64 |
| 52507 | ClamAV database update | 1,291 | 0 | 1,291 |
| 31151 | Multiple web server 400 error codes from same source ip. | 368 | 368 | 0 |
| 20152 | Multiple IDS alerts for same id. | 269 | 0 | 269 |
| 9705 | Dovecot Invalid User Login Attempt. | 224 | 0 | 224 |
| 5503 | PAM: User login failed. | 178 | 0 | 178 |
| 20151 | Multiple IDS events from same source ip. | 109 | 0 | 109 |
| 2501 | syslog: User authentication failure. | 58 | 0 | 58 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 30 | 0 | 30 |
| 20100 | First time this IDS alert is generated. | 28 | 0 | 28 |
| 5551 | PAM: Multiple failed logins in a small period of time. | 17 | 0 | 17 |
| 31516 | Suspicious URL access. | 12 | 12 | 0 |
| 9751 | Dovecot brute force attack (multiple auth failures). | 10 | 0 | 10 |
| 5501 | PAM: Login session opened. | 8 | 4 | 4 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 7 | 7 | 0 |
| 5502 | PAM: Login session closed. | 6 | 2 | 4 |
| 80730 | Auditd: SELinux permission check. | 4 | 0 | 4 |
| 20161 | Multiple IDS events from same source ip (ignoring now this srcip and id). | 3 | 0 | 3 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 3 | 0 | 3 |
| 5715 | sshd: authentication success. | 3 | 0 | 3 |
| 31104 | Common web attack. | 2 | 2 | 0 |
| 31122 | Web server 500 error code (Internal Error). | 2 | 2 | 0 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| ids | 33,400 | 0 | 33,400 |
| dovecot | 28,314 | 0 | 28,314 |
| authentication_success | 28,092 | 5 | 28,087 |
| suricata | 16,692 | 0 | 16,692 |
| web | 5,255 | 5,188 | 67 |
| accesslog | 5,232 | 5,168 | 64 |
| attack | 4,877 | 4,810 | 67 |
| clamd | 1,291 | 0 | 1,291 |
| freshclam | 1,291 | 0 | 1,291 |
| virus | 1,291 | 0 | 1,291 |
| authentication_failed | 460 | 0 | 460 |
| recon | 369 | 368 | 1 |
| web_scan | 368 | 368 | 0 |
| syslog | 275 | 10 | 265 |
| invalid_login | 224 | 0 | 224 |
| pam | 209 | 6 | 203 |
| access_control | 58 | 0 | 58 |
| fts | 28 | 0 | 28 |
| authentication_failures | 27 | 0 | 27 |
| appsec | 15 | 12 | 3 |
| access_denied | 8 | 8 | 0 |
| apache | 8 | 8 | 0 |
| audit | 4 | 0 | 4 |
| audit_selinux | 4 | 0 | 4 |
| sshd | 4 | 0 | 4 |
| sudo | 3 | 3 | 0 |
| system_error | 2 | 2 | 0 |
| su | 1 | 1 | 0 |

## wardbeck

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 63,694 | 5,222 | 58,472 |
| suricata | 24,510 | 17 | 24,493 |

### By rule (top 25 of 28)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 9701 | Dovecot Authentication Success. | 32,433 | 0 | 32,433 |
| 86601 | Suricata: Alert - SURICATA TLS invalid record/traffic | 24,510 | 17 | 24,493 |
| 20101 | IDS event. | 23,893 | 0 | 23,893 |
| 31101 | Web server 400 error code. | 4,951 | 4,808 | 143 |
| 52507 | ClamAV database update | 1,080 | 0 | 1,080 |
| 31151 | Multiple web server 400 error codes from same source ip. | 370 | 370 | 0 |
| 20152 | Multiple IDS alerts for same id. | 336 | 0 | 336 |
| 20151 | Multiple IDS events from same source ip. | 150 | 0 | 150 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 108 | 9 | 99 |
| 20100 | First time this IDS alert is generated. | 80 | 0 | 80 |
| 9705 | Dovecot Invalid User Login Attempt. | 72 | 0 | 72 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 51 | 0 | 51 |
| 2501 | syslog: User authentication failure. | 48 | 0 | 48 |
| 5501 | PAM: Login session opened. | 28 | 4 | 24 |
| 5503 | PAM: User login failed. | 24 | 0 | 24 |
| 5502 | PAM: Login session closed. | 20 | 2 | 18 |
| 31516 | Suspicious URL access. | 12 | 12 | 0 |
| 5715 | sshd: authentication success. | 11 | 0 | 11 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 7 | 7 | 0 |
| 5706 | sshd: insecure connection attempt (scan). | 4 | 0 | 4 |
| 80730 | Auditd: SELinux permission check. | 4 | 0 | 4 |
| 5402 | Successful sudo to ROOT executed. | 3 | 2 | 1 |
| 31104 | Common web attack. | 2 | 2 | 0 |
| 31122 | Web server 500 error code (Internal Error). | 2 | 2 | 0 |
| 5403 | First time user executed sudo. | 2 | 1 | 1 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| ids | 49,020 | 17 | 49,003 |
| dovecot | 32,505 | 0 | 32,505 |
| authentication_success | 32,473 | 5 | 32,468 |
| suricata | 24,510 | 17 | 24,493 |
| web | 5,454 | 5,212 | 242 |
| accesslog | 5,325 | 5,182 | 143 |
| attack | 5,074 | 4,832 | 242 |
| clamd | 1,080 | 0 | 1,080 |
| freshclam | 1,080 | 0 | 1,080 |
| virus | 1,080 | 0 | 1,080 |
| recon | 374 | 370 | 4 |
| web_scan | 370 | 370 | 0 |
| authentication_failed | 144 | 0 | 144 |
| syslog | 141 | 10 | 131 |
| appsec | 121 | 22 | 99 |
| fts | 80 | 0 | 80 |
| invalid_login | 72 | 0 | 72 |
| pam | 72 | 6 | 66 |
| access_control | 48 | 0 | 48 |
| sshd | 15 | 0 | 15 |
| access_denied | 8 | 8 | 0 |
| apache | 8 | 8 | 0 |
| sudo | 5 | 3 | 2 |
| audit | 4 | 0 | 4 |
| audit_selinux | 4 | 0 | 4 |
| system_error | 2 | 2 | 0 |
| su | 1 | 1 | 0 |

## wheeler

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 535,310 | 419,295 | 116,015 |
| suricata | 68,629 | 36 | 68,593 |

### By rule (top 25 of 31)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 31101 | Web server 400 error code. | 387,550 | 387,515 | 35 |
| 86601 | Suricata: Alert - SURICATA TLS invalid record/traffic | 68,629 | 36 | 68,593 |
| 20101 | IDS event. | 66,566 | 0 | 66,566 |
| 9701 | Dovecot Authentication Success. | 45,711 | 0 | 45,711 |
| 31151 | Multiple web server 400 error codes from same source ip. | 30,503 | 30,501 | 2 |
| 52507 | ClamAV database update | 1,200 | 0 | 1,200 |
| 20152 | Multiple IDS alerts for same id. | 1,016 | 0 | 1,016 |
| 20151 | Multiple IDS events from same source ip. | 710 | 0 | 710 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 580 | 556 | 24 |
| 31516 | Suspicious URL access. | 444 | 444 | 0 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 197 | 0 | 197 |
| 31104 | Common web attack. | 172 | 172 | 0 |
| 9705 | Dovecot Invalid User Login Attempt. | 161 | 0 | 161 |
| 20100 | First time this IDS alert is generated. | 113 | 0 | 113 |
| 5503 | PAM: User login failed. | 97 | 0 | 97 |
| 30306 | Apache: Attempt to access forbidden directory index. | 83 | 83 | 0 |
| 20161 | Multiple IDS events from same source ip (ignoring now this srcip and id). | 72 | 0 | 72 |
| 2501 | syslog: User authentication failure. | 72 | 0 | 72 |
| 80730 | Auditd: SELinux permission check. | 24 | 0 | 24 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 10 | 9 | 1 |
| 5706 | sshd: insecure connection attempt (scan). | 6 | 0 | 6 |
| 31122 | Web server 500 error code (Internal Error). | 5 | 5 | 0 |
| 5501 | PAM: Login session opened. | 5 | 3 | 2 |
| 5551 | PAM: Multiple failed logins in a small period of time. | 4 | 0 | 4 |
| 5402 | Successful sudo to ROOT executed. | 2 | 2 | 0 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| web | 419,348 | 419,286 | 62 |
| accesslog | 418,230 | 418,193 | 37 |
| attack | 388,177 | 388,141 | 36 |
| ids | 137,303 | 36 | 137,267 |
| suricata | 68,629 | 36 | 68,593 |
| dovecot | 45,873 | 0 | 45,873 |
| authentication_success | 45,718 | 4 | 45,714 |
| recon | 30,509 | 30,501 | 8 |
| web_scan | 30,503 | 30,501 | 2 |
| clamd | 1,200 | 0 | 1,200 |
| freshclam | 1,200 | 0 | 1,200 |
| virus | 1,200 | 0 | 1,200 |
| access_denied | 663 | 639 | 24 |
| apache | 663 | 639 | 24 |
| appsec | 455 | 454 | 1 |
| authentication_failed | 330 | 0 | 330 |
| syslog | 191 | 9 | 182 |
| invalid_login | 161 | 0 | 161 |
| fts | 113 | 0 | 113 |
| pam | 108 | 5 | 103 |
| access_control | 72 | 0 | 72 |
| audit | 24 | 0 | 24 |
| audit_selinux | 24 | 0 | 24 |
| sshd | 7 | 0 | 7 |
| authentication_failures | 5 | 0 | 5 |
| system_error | 5 | 5 | 0 |
| sudo | 3 | 3 | 0 |
| su | 1 | 1 | 0 |

## wilson

### By source system

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| wazuh | 560,265 | 426,914 | 133,351 |
| suricata | 65,038 | 44 | 64,994 |

### By rule (top 25 of 31)

| Rule | Description | Total | Attack | Benign |
|---|---|---:|---:|---:|
| 31101 | Web server 400 error code. | 395,133 | 395,054 | 79 |
| 9701 | Dovecot Authentication Success. | 66,468 | 0 | 66,468 |
| 86601 | Suricata: Alert - SURICATA TLS invalid handshake message | 65,038 | 44 | 64,994 |
| 20101 | IDS event. | 62,718 | 0 | 62,718 |
| 31151 | Multiple web server 400 error codes from same source ip. | 30,548 | 30,547 | 1 |
| 52507 | ClamAV database update | 1,152 | 0 | 1,152 |
| 20152 | Multiple IDS alerts for same id. | 1,012 | 0 | 1,012 |
| 20151 | Multiple IDS events from same source ip. | 854 | 0 | 854 |
| 30305 | Apache: Attempt to access forbidden file or directory. | 577 | 553 | 24 |
| 31516 | Suspicious URL access. | 461 | 461 | 0 |
| 20162 | Multiple IDS alerts for same id (ignoring now this id). | 194 | 0 | 194 |
| 31104 | Common web attack. | 184 | 184 | 0 |
| 9705 | Dovecot Invalid User Login Attempt. | 160 | 0 | 160 |
| 31509 | CMS (WordPress or Joomla) login attempt. | 151 | 9 | 142 |
| 20100 | First time this IDS alert is generated. | 144 | 0 | 144 |
| 20161 | Multiple IDS events from same source ip (ignoring now this srcip and id). | 116 | 0 | 116 |
| 5503 | PAM: User login failed. | 97 | 0 | 97 |
| 30306 | Apache: Attempt to access forbidden directory index. | 84 | 84 | 0 |
| 2501 | syslog: User authentication failure. | 58 | 0 | 58 |
| 5501 | PAM: Login session opened. | 39 | 4 | 35 |
| 5502 | PAM: Login session closed. | 33 | 2 | 31 |
| 80730 | Auditd: SELinux permission check. | 24 | 0 | 24 |
| 5715 | sshd: authentication success. | 15 | 0 | 15 |
| 31122 | Web server 500 error code (Internal Error). | 11 | 11 | 0 |
| 5706 | sshd: insecure connection attempt (scan). | 9 | 0 | 9 |

### By rule group

| Key | Total | Attack | Benign |
|---|---:|---:|---:|
| web | 427,150 | 426,904 | 246 |
| accesslog | 425,876 | 425,796 | 80 |
| attack | 395,930 | 395,709 | 221 |
| ids | 130,076 | 44 | 130,032 |
| dovecot | 66,633 | 0 | 66,633 |
| authentication_success | 66,523 | 5 | 66,518 |
| suricata | 65,038 | 44 | 64,994 |
| recon | 30,557 | 30,547 | 10 |
| web_scan | 30,548 | 30,547 | 1 |
| clamd | 1,152 | 0 | 1,152 |
| freshclam | 1,152 | 0 | 1,152 |
| virus | 1,152 | 0 | 1,152 |
| access_denied | 661 | 637 | 24 |
| apache | 661 | 637 | 24 |
| appsec | 613 | 471 | 142 |
| authentication_failed | 315 | 0 | 315 |
| syslog | 268 | 10 | 258 |
| pam | 177 | 6 | 171 |
| invalid_login | 160 | 0 | 160 |
| fts | 144 | 0 | 144 |
| access_control | 58 | 0 | 58 |
| audit | 24 | 0 | 24 |
| audit_selinux | 24 | 0 | 24 |
| sshd | 24 | 0 | 24 |
| authentication_failures | 13 | 0 | 13 |
| system_error | 11 | 11 | 0 |
| sudo | 8 | 3 | 5 |
| su | 1 | 1 | 0 |
