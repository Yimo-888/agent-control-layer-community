<a name="english"></a>

# Community and enterprise scope

**English** · [简体中文](#zh-cn)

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

---

<a name="zh-cn"></a>

## 社区版与企业版范围

[English](#english) · **简体中文**

本仓库的项目代码、文档、测试和示例采用 [Apache 2.0](../LICENSE)。第三方依赖和外部服务保留各自的许可条款。社区版可以独立部署，无需订阅或专有运行服务。

| 社区版已提供 | 未来可独立开发的商业功能 |
| --- | --- |
| 公司隔离、团队、基础角色与访问控制 | 单点登录、SCIM 用户同步、高级组织策略 |
| 智能体注册、密钥、工具策略、人工处理与恢复 | 企业内部基础设施的专属集成 |
| 时间线、只追加审计、费用估算和评测工具 | 合规报告与托管的数据保留策略 |
| 本地部署、SDK、示例和测试 | 托管服务、集群运维和支持合同 |

右栏是规划内容，尚无发布日期。使用本仓库中的功能无需购买右栏服务。

### 如何维护版本边界

通用功能和安全修复在公开仓库中开发。专有模块、客户配置、部署凭据和真实任务记录应保存在独立的私有仓库。私有部署通过已记录的 API 或审查过的社区版提交进行集成，并固定所用版本。

发布前逐文件检查变更，执行[贡献指南](../CONTRIBUTING.md#zh-cn)中的检查。不要镜像私有 Git 历史。涉及客户数据的问题请使用模拟样本复现。
