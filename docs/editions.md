# Community Edition and possible commercial features

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/docs/editions.md)

Community Edition is free to run on your own servers. All features in this repository work without a subscription or a license server.

| Community Edition · Available now | Possible commercial features · Not yet available |
| --- | --- |
| Company data separation, teams and roles | Single sign-on and automatic account provisioning |
| Agent registration, keys, tool rules and human review | Custom connections to private infrastructure |
| Task timelines, audit logs, estimated costs and evaluations | Compliance reports and managed data retention |
| Self-hosting, Python SDK, examples and tests | Managed hosting and operations across multiple deployments |

The right column lists possible directions. No release dates are set. The code, documentation, tests and examples here use [Apache-2.0](../LICENSE). External dependencies and services keep their own terms.

## Maintaining the boundary

Develop shared features and security fixes in the public repository. Keep any future proprietary modules, customer configuration, deployment credentials and real traces in separate private repositories. Integrate through the documented API or a reviewed version of this core. Pin the commit used in private deployments.

Review public changes by file and run the checks in [CONTRIBUTING.md](../CONTRIBUTING.md). Never mirror private Git history into this repository. Publish synthetic reproductions for bugs that involve customer data.
