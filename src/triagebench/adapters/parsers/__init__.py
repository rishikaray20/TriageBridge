"""Generic log-format parsers (syslog, Apache, auditd, Suricata EVE, OpenVPN, Exim).

Each class implements the `LogParser` port and is pure: it turns one line into a
`ParsedLine` with ECS-style fields (see `docs/notes/field_mapping.md`). Dataset adapters
register them by file pattern in the `ParserRegistry`.
"""
