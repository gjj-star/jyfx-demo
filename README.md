#首先这是一坨大便
# 经营透视智能体服务

这是一个从 Flask 单机版本迁移出来的 FastAPI + SQLAlchemy 模块化单体。
原有 `agent/` 分析逻辑被保留为领域引擎，服务层改为数据库状态和后台 Worker。

## 启动

```powershell
.\run.ps1
```

或：

```bat
run.bat
```

服务默认监听 `http://127.0.0.1:8000`，Swagger 文档在 `/docs`。

## 配置

复制 `.env.example` 为 `.env` 后按需修改。

默认使用 SQLite：

```env
DATABASE_URL=sqlite+aiosqlite:///./data/jt_agent.db
```

后续可切换 PostgreSQL：

```env
DATABASE_URL=postgresql+asyncpg://user:password@localhost:5432/jt_agent
```

## 主要接口

- `POST /api/v1/jobs`：上传 Excel 并创建分析任务
- `GET /api/v1/jobs`：任务列表
- `GET /api/v1/jobs/{job_id}`：任务进度
- `POST /api/v1/jobs/{job_id}/cancel`：取消待执行任务
- `GET /api/v1/jobs/{job_id}/facts`：读取分析事实
- `GET /api/v1/jobs/{job_id}/reports`：列出输出报告
- `GET /api/v1/jobs/{job_id}/outputs/{path}`：下载输出文件

## 结构

```text
agent/                 现有领域分析引擎
app/
  api/routes.py        FastAPI 路由
  core/config.py       配置
  core/database.py     SQLAlchemy 异步连接
  models.py            Job/File 数据模型
  schemas.py           Pydantic 模型
  services.py          上传、任务、文件服务
  worker.py            DB-backed 后台 Worker
  main.py              应用入口
data/                  运行数据，默认不提交
```

当前先按内部单租户使用；认证、租户、RBAC 和数据库迁移可在现有 `AnalysisJob` 模型上增量补齐。
