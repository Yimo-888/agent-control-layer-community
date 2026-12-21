<a name="english"></a>

# Reporting a security issue

**English** · [简体中文](#zh-cn)

Please use [GitHub private vulnerability reporting](https://github.com/Yimo-888/agent-control-layer-community/security/advisories/new) for suspected security issues. If the form is unavailable, open an issue asking for a private contact channel without disclosing technical details.

Include the affected commit, a minimal reproduction using synthetic data, the observed effect and the expected behavior. Omit credentials, user data, private prompts, live traces, cookies and database exports. Revoke exposed agent keys promptly.

## Trust boundaries

- The service authorizes requests it receives. Connectors report results and usage. Enforce tool access in trusted infrastructure.
- Company administrators can read the company's audit trail. Prompts, private arguments and credentials do not belong in event labels, policy values or feedback.
- Keep the local demo and development settings on loopback. Use the restricted database role for production services.
- Review [deployment guidance](docs/operations.md) and the [API contract](runtime/README.md) before connecting real systems.

---

<a name="zh-cn"></a>

## 安全问题报告

[English](#english) · **简体中文**

发现疑似安全问题时，请通过 [GitHub 私密漏洞报告](https://github.com/Yimo-888/agent-control-layer-community/security/advisories/new) 联系维护者。若表单不可用，只在公开议题中请求私下联系方式，避免披露技术细节。

请提供受影响的提交、使用模拟数据的最小复现步骤、实际影响和预期行为。请勿附带凭据、用户数据、私有提示词、线上任务记录、Cookie 或数据库导出文件。如有密钥泄露，请及时吊销。

### 信任边界

- 平台只对收到的请求执行授权。结果和用量由连接器上报。工具权限必须在企业可信环境中落实。
- 公司管理员可以查看本公司的审计记录。事件标签、策略和反馈中不应出现提示词、私密参数或凭据。
- 演示和开发服务仅供本机使用。正式部署时应使用受限数据库角色。
- 接入真实系统前请阅读[部署指南](docs/operations.md#zh-cn)和[接口协议](runtime/README.md#zh-cn)。
