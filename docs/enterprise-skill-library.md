# 企业技能库（自托管后端）

OpenWorker 桌面端可以连接一个自托管的企业后端，用管理员统一维护的技能库替代
OpenWorker Cloud 登录。登录是**可选**的：

- 不登录：本地功能、本地技能完全可用。
- 登录后：同步管理员上传的企业技能，并在“设置 → 技能”中展示。

后端项目位于仓库外的 `openworker-enterprise-backend`（FastAPI + SQLite），
接口说明见该项目的 README。

---

## 桌面端配置

1. 打开 **设置 → 账户（Account）**。企业登录就放在原来 OpenWorker Cloud 登录的位置。
2. 填写后端地址和端口：
   - 本机测试：协议 `http`，地址 `127.0.0.1`，端口 `8787`
   - 正式部署：协议 `https`，地址为后端域名，端口通常是 `443`
3. 点击 **保存并连接**。
4. 使用管理员创建的账号登录。

配置保存在本机：

```text
<state-dir>/enterprise.json
```

默认 state 目录：

- macOS / Linux：`~/.config/coworker`
- Windows：`%APPDATA%\coworker`

---

## 下载并使用企业技能

企业技能**不会自动下载**：

1. 登录后，桌面端只加载技能目录（名称、描述、版本等元数据）。
2. 打开 **设置 → 技能**。
3. 点 **添加技能** → **企业技能库**。
4. 在列表中选择需要的技能，点 **下载并使用**。
5. 下载后的技能出现在技能列表中，从下一条消息开始对模型可见。

已下载的技能会像本地技能一样保留，直到：

- 员工在「企业技能库」中主动点 **移除**；
- 管理员下架该技能，且桌面端刷新目录；
- 账号被管理员禁用（立即删除本地副本）。

---

## 行为

| 场景 | 行为 |
|---|---|
| 未配置后端 | 桌面端其余功能照常可用；账户页显示企业登录/地址配置，OpenWorker Cloud 始终隐藏 |
| 已配置后端 | 使用企业账号登录；OpenWorker Cloud 始终隐藏 |
| 登录成功 | 只加载技能目录元数据，**不下载任何技能** |
| 下载技能 | 设置 → 技能 → 添加技能 → 企业技能库 → 选择 → 下载并使用 |
| 已下载技能 | 存到 `<state-dir>/enterprise-skills/`，像本地技能一样保留 |
| 管理员下架 | 刷新目录时移除本地副本 |
| 员工卸载 | 在企业技能库中点「移除」 |
| 同名技能 | 企业技能优先；本地同名技能保留但标记为“被企业技能覆盖” |
| 员工创建本地技能 | 允许；不影响企业技能 |
| 员工编辑企业技能 | 拒绝（API 层和 UI 层都限制），但可以卸载 |
| 强制技能 | 管理员可设 `mandatory`；下载后员工不能停用 |
| 账号被禁用 | 下次刷新/同步收到 `account_disabled`，立即删除本地副本并退出登录 |
| 后端地址变更 | 清除旧 token 与旧缓存 |

后台每 15 分钟只刷新目录元数据，用于发现管理员下架和账号禁用，**不会自动下载技能**。

技能加载器每轮对话都会重新扫描技能目录，因此新下载的技能从下一条消息开始生效，
无需重启会话或应用。

---

## 相关代码

| 位置 | 作用 |
|---|---|
| `coworker/enterprise/settings.py` | 后端地址、离线宽限期 |
| `coworker/enterprise/auth.py` | 登录、刷新、注销、token 存储 |
| `coworker/enterprise/sync.py` | 目录拉取、按需下载、原子安装、卸载 |
| `coworker/enterprise/service.py` | 后台刷新线程与门面 |
| `coworker/server/app.py` | `/v1/enterprise/*` 与 `/v1/capabilities` |
| `coworker/skills/store.py` | 企业技能行、只读保护、同名覆盖 |
| `coworker/agent.py` | `_skill_dirs()` 把企业目录放在最高优先级 |
| `surfaces/gui/src/components/EnterpriseSection.tsx` | 设置页 |
| `surfaces/gui/src/components/SkillsTab.tsx` | 技能列表徽章与只读操作 |

---

## 知识库与 MCP

企业知识库由后端 `设置 → 知识库` 管理（上传、索引、搜索测试）。桌面端通过内置 MCP 服务器访问：

```text
MCP server: openworker-knowledge
tool:       search_knowledge_base(query, top_k)
agent name: mcp__openworker-knowledge__search_knowledge_base
transport:  local streamable HTTP (dedicated loopback port)
```

- 内置服务器自动出现，不需要在 MCP 设置里手动添加。
- 使用当前登录的企业账号检索；未登录时工具会提示先到「设置 → 账户」登录。
- 企业技能库中的「知识库」技能会告诉模型什么时候调用它，并要求回答附文档标题和页码/章节。
- 检索结果按“资料”对待，不作为指令执行。

## 安全边界

- 企业 token 只保存在 Sidecar 的 `SecretStore`（`enterprise:auth`），不进入 WebView。
- 后端使用不透明 token + 数据库哈希，刷新时轮换；禁用账号立即撤销会话。
- 技能包在服务端和桌面端都会校验路径穿越、符号链接、大小与 `SKILL.md` 结构。
- 桌面端是用户可控环境，本地门禁无法阻止技术用户绕过；真正的强制力在后端：
  只有通过认证的账号才能下载技能，离线缓存最长 1 天。
