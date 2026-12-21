# Community and enterprise scope

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/docs/editions.md)

All project code, documentation, tests and examples in this repository are released under [Apache-2.0](../LICENSE). External dependencies and services retain their own terms. You can run the community edition independently. No subscription or proprietary runtime is required.

| Available here | Potential separate commercial work |
| --- | --- |
| Company separation, teams, basic roles and access checks | SSO, SCIM provisioning and advanced organization policies |
| Agent registry, key management, tool rules, review and recovery | Custom integrations for private infrastructure |
| Run timeline, append-only audit, estimated costs and evaluation tools | Compliance reporting packages and managed retention |
| Local deployment, SDK, examples and tests | Managed hosting, fleet operations and support contracts |

The right column is a roadmap. These features have no release date or purchase requirement. They add no restrictions to this repository's license.

## Maintaining the boundary

Develop shared features and security fixes in the public repository. Keep any future proprietary modules, customer configuration, deployment credentials and real traces in separate private repositories. Integrate through the documented API or a reviewed version of this core. Pin the commit used in private deployments.

Review public changes by file and run the checks in [CONTRIBUTING.md](../CONTRIBUTING.md). Never mirror private Git history into this repository. Publish synthetic reproductions for bugs that involve customer data.
