# AgentView

AgentView 是一个基于 AI 的 Web 编程助手（Web Coding Agent）。它通过对话驱动，让大语言模型帮你从零开始创建、编辑、运行和预览前端/全栈项目。

> 本项目参考了 meoo 项目的设计思路，并针对项目目录包装、中文乱码、后台运行等场景做了定制改进。

## 功能特性

- 🤖 **对话式 AI 编程**：基于 AgentScope 的 Agent 工作流，支持工具调用与 SSE 实时推送。
- 📝 **内置代码编辑器**：基于 Monaco Editor，支持代码高亮、编辑与文件变更通知。
- 📁 **文件管理**：新建/上传/下载文件与文件夹，支持项目 ZIP 下载。
- 🌐 **实时预览**：自动识别 Vite/Next.js 项目并启动开发服务器，支持静态 HTML 预览。
- 💻 **终端与 Shell**：在浏览器中执行命令，支持后台运行长任务。
- ⏹️ **对话控制**：可随时停止当前 AI 输出。
- 🔧 **MCP / Skills 扩展**：支持 `.agentview/skills/` 自定义 Skill 与 MCP 服务器配置。

## 技术栈

- **后端**：Python 3.10+、FastAPI、AgentScope、Pydantic、SQLite（aiosqlite）、Uvicorn、SSE
- **前端**：Vue 3 + TypeScript、Vite、Monaco Editor、Marked、Axios、Vue Router
- **其他**：JWT 认证、CORS、异步文件/终端/开发服务器管理

## 项目结构

```
AgentView/
├── backend/                 # FastAPI 后端
│   ├── app/
│   │   ├── agent/           # AgentScope Agent、工具、Session
│   │   ├── api/             # REST API 路由
│   │   ├── services/        # 开发服务器、终端等服务
│   │   ├── utils/           # 工具函数
│   │   ├── main.py          # FastAPI 入口
│   │   └── config.py        # 配置
│   ├── projects/            # 用户项目存放目录
│   ├── .env                 # 环境变量
│   ├── requirements.txt
│   └── app.py               # 一键启动入口
├── front/                   # Vue 3 前端
│   ├── src/
│   │   ├── components/      # 组件（聊天、编辑器、文件树、预览等）
│   │   ├── pages/           # 页面
│   │   ├── api/             # 后端 API 封装
│   │   ├── router/          # Vue Router
│   │   └── App.vue
│   ├── package.json
│   └── vite.config.ts
└── meoo/                    # 本地参考项目（可选）
```

## 快速开始

### 1. 克隆仓库

```bash
git clone https://github.com/<your-username>/AgentView.git
cd AgentView
```

### 2. 配置后端

进入 `backend` 目录，安装依赖：

```bash
cd backend

# 建议使用 conda / venv
pip install -r requirements.txt
```

复制 `.env` 并根据你的 LLM 服务填写：

```bash
cp .env .env.local   # 或直接修改 .env
```

关键配置项：

```ini
LLM_API_KEY=your-api-key
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o
LLM_PROVIDER=openai

JWT_SECRET=change-me-to-a-random-secret-string
DATABASE_URL=sqlite+aiosqlite:///./agentview.db
PROJECTS_DIR=./projects
```

> 注意：Windows 下请确保 `app.py` 中 `reload=False`（已默认设置），否则服务可能崩溃。

### 3. 启动后端

```bash
cd backend
python app.py
```

后端默认运行在 `http://127.0.0.1:8000`。

### 4. 启动前端

另开终端：

```bash
cd front
npm install
npm run dev
```

前端默认运行在 `http://localhost:5173`，并已配置好到 `http://127.0.0.1:8000` 的代理。

### 5. 使用

1. 打开 `http://localhost:5173` 注册/登录。
2. 创建新项目。
3. 在左侧聊天面板输入需求，例如：“帮我创建一个扫雷游戏”。
4. AI 会自动写代码、安装依赖、启动开发服务器，并在右侧预览。

## 环境变量说明

| 变量 | 说明 | 默认值 |
|---|---|---|
| `LLM_API_KEY` | 大模型 API Key | - |
| `LLM_BASE_URL` | 大模型 API 基础地址 | `https://api.openai.com/v1` |
| `LLM_MODEL` | 模型名称 | `gpt-4o` |
| `LLM_PROVIDER` | 提供商 | `openai` |
| `JWT_SECRET` | JWT 签名密钥 | `change-me` |
| `JWT_EXPIRE_MINUTES` | Token 过期时间 | `10080` |
| `DATABASE_URL` | SQLite 数据库地址 | `sqlite+aiosqlite:///./agentview.db` |
| `PROJECTS_DIR` | 项目存放目录 | `./projects` |
| `CONTEXT_TRIGGER_RATIO` | AgentScope 上下文压缩触发比例 | `0.7` |
| `CONTEXT_RESERVE_RATIO` | AgentScope 上下文压缩保留比例 | `0.2` |

## 自定义扩展

### 自定义 Skills

在项目工作区的 `.agentview/skills/` 目录下放置包含 `SKILL.md` 的文件夹，Agent 会自动加载并调用。

### MCP 配置

`.agentview/mcp.json` 中配置标准 `mcpServers` 格式，即可让 Agent 调用外部 MCP 工具。

## 注意事项

- 本项目主要用于本地开发和学习，请勿在生产环境直接使用默认 `JWT_SECRET`。
- Windows 终端输出采用 UTF-8 → cp936 → gbk → gb2312 → mbcs 多级解码，避免中文乱码。
- 长命令（如 `npm run dev`）支持“后台运行”，不会阻塞对话。
- 项目 ZIP 下载会自动排除 `.git`、`node_modules`、`.venv`、`.next`、`dist`、`build`、`__pycache__`。

## 贡献与许可

欢迎 Issue 和 PR！

本项目基于 [MIT License](LICENSE) 开源。

## 致谢

- 项目灵感与部分交互逻辑参考了 meoo 项目。
- 编辑器组件基于 [Monaco Editor](https://microsoft.github.io/monaco-editor/)。
- AI Agent 框架基于 [AgentScope](https://github.com/modelscope/agentscope)。
