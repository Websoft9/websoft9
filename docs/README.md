# Websoft9 Documentation

Welcome to the Websoft9 documentation. Websoft9 is a web-based PaaS/Linux Panel for running 200+ open source applications on your own server.

## Quick Navigation

| Document | Description |
|----------|-------------|
| [Getting Started](user.md) | Installation, first login, and basic usage |
| [Architecture](architecture.md) | System architecture, components, and design decisions |
| [AI 助手：Pydantic AI 方案](ai-assistant-pydantic-design.md) | 原生场景与对话、模型配置、工具权限、工作目录 |
| [ARM 与容器构建优化方案](arm-container-optimization.md) | ARM64 支持评估与容器构建优化方案 |
| [Developer Guide](developer.md) | Development environment setup, coding standards, and contribution workflow |
| [Platform Upgrade Testing](upgrade-testing.md) | 模拟平台升级成功 / 失败与回滚的测试手册 |
| [Custom Application Development](local-app-store.md) | Build and publish local Docker Compose applications in the App Store |
| [应用安装密钥](app-secrets.md) | `env.secrets` 声明形态、`base64`/`fernet`/`jwt` 规则与共享字典同步 |
| [API Reference](api-reference.md) | AppHub REST API endpoints and usage |
| [Deployment](deployment.md) | Production deployment, cloud marketplace, and operations |
| [项目漏洞治理机制](vulnerability-management.md) | 漏洞来源分类、扫描原理与盲区、阻断策略、落地路线 |
| [安全扫描与整改记录](security-audit.md) | 2026-12-21 安全扫描发现、风险等级与最小修复建议 |
| [AWS CloudFormation WordPress + RDS](aws-cloudformation-websoft9-wordpress-rds.md) | AWS deployment architecture for Websoft9, WordPress, and RDS |
| [FAQ](faq.md) | Frequently asked questions |
| [应用数据库信息问题与优化建议](my-apps-database-info-issue.md) | 「数据 → 数据库」展示问题的核实结论、优化方案与分期计划 |

## Project Resources

- [Main Repository](https://github.com/Websoft9/websoft9)
- [Application Templates](https://github.com/Websoft9/docker-library)
- [Issue Tracker](https://github.com/Websoft9/websoft9/issues)
- [Contributing Guide](../CONTRIBUTING.md)
- [Security Policy](../SECURITY.md)
- [Changelog](../CHANGELOG.md)

## Product Overview

Websoft9 packages four key open source components into a single-container control plane:

- **Gitea** — Git repository and embedded workspace
- **Portainer** — Container and stack management
- **Nginx Proxy Manager** — Reverse proxy, SSL, and domain management
- **AppHub** — Application catalog, lifecycle, and business API

All four run inside one Docker container, managed by supervisord, and exposed through a unified web console at port `9000`.
