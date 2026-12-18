# 在不同电脑之间迁移聊天历史

OpenWorker 的聊天历史保存在桌面端的状态目录里，不在项目文件夹中。

## 状态目录位置

| 系统 | 路径 |
|---|---|
| Windows | `%APPDATA%\coworker`（通常是 `C:\Users\<用户名>\AppData\Roaming\coworker`） |
| macOS / Linux | `~/.config/coworker` |
| 任意系统（覆盖） | 环境变量 `COWORKER_STATE_DIR` 指定的目录 |

## 历史相关文件

| 文件/目录 | 内容 | 是否必须 |
|---|---|---|
| `conversations/<session_id>.jsonl` | 每个会话一个文件，逐行保存消息正文 | 必须 |
| `coworker.db` | SQLite：会话标题、固定/归档、工作区、用量、记忆等 | 必须 |
| `recordings.db` | 每轮步骤轨迹、耗时、token 用量、答案脚注 | 可选 |
| `teams.db`、`journal.db`、`inbox.json`、`attachments/` | 团队/看板/收件箱/工作项附件 | 用到了再拷 |
| `prefs.json` | 界面偏好、scratch 目录等本机设置 | 可选，不建议跨机覆盖 |
| `secrets.json` | 模型 API Key 等密钥 | **不要拷**，在目标机器重新配置 |
| `enterprise.json`、`enterprise-skills/` | 企业登录态与已下载技能 | 不要拷，目标机器重新登录即可 |

注意：

- 会话记录里的“工作区/文件夹”是源机器上的绝对路径（例如 `C:\Users\A\...`），目标机器上不存在时历史仍可查看，但该会话关联的项目文件需要另外拷贝。
- 临时文件在 `<用户目录>/OpenWorker/<session_id>`（Windows 为 `C:\Users\<用户>\OpenWorker`），需要的话单独拷。
- 迁移前两台机器都应**完全退出** OpenWorker。

## 方式一：使用打包脚本（推荐）

仓库自带仅依赖标准库的脚本 `scripts/history_bundle.py`。

### 在源电脑导出

```bash
python3 scripts/history_bundle.py export -o openworker-history.zip --with-recordings
```

Windows：

```powershell
py -3 scripts\history_bundle.py export -o openworker-history.zip --with-recordings
```

`--with-recordings` 会把 `recordings.db`（步骤轨迹和用量）一起打包，可省略。

### 把 zip 拷到目标电脑并导入

先完全退出目标电脑上的 OpenWorker，然后：

```bash
python3 scripts/history_bundle.py import openworker-history.zip
```

Windows：

```powershell
py -3 scripts\history_bundle.py import openworker-history.zip
```

- 目标机器第一次使用（状态目录还没有 `coworker.db`）：直接写入完整历史。
- 目标机器已有历史：按 `session_id` 合并，只新增目标机没有的会话，**不会覆盖**已有会话；加 `--overwrite` 才会覆盖同名会话。
- 需要同时导入轨迹：在 `import` 后加 `--with-recordings`。

## 方式二：手动拷贝文件

1. 两台电脑都完全退出 OpenWorker。
2. 在源电脑的 `%APPDATA%\coworker` 中复制：
   - `coworker.db`
   - `conversations\` 整个文件夹
   - 可选：`recordings.db`（以及同名的 `-wal`、`-shm`）
3. 粘贴到目标电脑的 `%APPDATA%\coworker`。
   - 目标机器已有历史时先备份整个目录；直接覆盖 `coworker.db` 会连带覆盖目标机器原有的会话元数据和记忆。
4. 启动目标电脑的 OpenWorker。

如果只想保留源机器的历史、完全替换目标机器内容，直接覆盖上述文件即可。
