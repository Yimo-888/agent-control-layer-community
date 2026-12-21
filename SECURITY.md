# Reporting a security issue

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/SECURITY.md)

Please use [GitHub private vulnerability reporting](https://github.com/Yimo-888/agent-control-layer-community/security/advisories/new) for suspected security issues. If the form is unavailable, open an issue asking for a private contact channel without disclosing technical details.

Include the affected commit, a minimal reproduction using synthetic data, the observed effect and the expected behavior. Omit credentials, user data, private prompts, live traces, cookies and database exports. Revoke exposed agent keys promptly.

## Trust boundaries

- The service authorizes requests it receives. Connectors report results and usage. Enforce tool access in trusted infrastructure.
- Company administrators can read the company's audit trail. Prompts, private arguments and credentials do not belong in event labels, policy values or feedback.
- Keep the local demo and development settings on loopback. Use the restricted database role for production services.
- Review [deployment guidance](docs/operations.md) and the [API contract](runtime/README.md) before connecting real systems.
