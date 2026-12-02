<p align="center">
  <img src="docs/images/logo.png" alt="Duck Insight" width="96" />
</p>

<h1 align="center">Duck Insight</h1>

<p align="center">
  从数据接入、探查到数仓工厂、指标口径、模型训练和智能问数，一条链路做完。<br/>
  后端 Flask，界面 Vue 3。没有 MySQL 时，直接用 SQLite。
</p>

<p align="center">
  <a href="https://insight.ducklab.dpdns.org/"><strong>在线演示</strong></a>
  &nbsp;·&nbsp;
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" />
  <img alt="Vue 3" src="https://img.shields.io/badge/Vue-3-42B883?logo=vue.js&logoColor=white" />
  <img alt="Flask" src="https://img.shields.io/badge/Flask-3-000000?logo=flask&logoColor=white" />
</p>

<p align="center">
  <img src="docs/images/login.jpg" alt="Duck Insight 登录页" width="920" />
</p>

## 能做什么

先把业务库或文件接进来，做探查和画像；再用 Data Agent 按蓝图配置 ODS / DIM / DWD / DWS，在数据开发里编排 DAG。指标口径统一维护后，可以训练模型、搭 BI 看板，也可以直接智能问数。大模型密钥和提示词模板加密保存在库里。

接入支持 CSV / Excel / MySQL，以及离线 DataX 同步和实时 Flink / Kafka / Doris 链路。

### 上手指南与工作台

登录后先看上手指南：探查 → Agent 配置 → 人工发布。工作台汇总数据集、已训练模型和最近训练。

<p align="center">
  <img src="docs/images/guide.jpg" alt="上手指南：探查、Agent 配置到人工发布" width="920" />
</p>

<p align="center">
  <img src="docs/images/dashboard.jpg" alt="工作台：数据集、训练任务和近 7 日次数" width="920" />
</p>

### 数据探查

对源库多表做表级画像、字段统计、关联发现和质量诊断，生成探查报告和 Agent 建模蓝图。

<p align="center">
  <img src="docs/images/profile.jpg" alt="数据探查中心：健康分、表画像与质量问题" width="920" />
</p>

### 数仓工厂 Data Agent

基于 LangGraph，按探查蓝图自动配置同步任务、分层 SQL 与全量 / T+1 两套 DAG。Agent 负责配置，跑数和推送 DolphinScheduler 仍由人工确认。

<p align="center">
  <img src="docs/images/dw-factory.jpg" alt="数仓工厂 Data Agent 作业列表" width="920" />
</p>

### 数据开发与 DAG

按业务域和计算引擎管理开发任务，在画布上拖拽离线同步（DataX）与开发任务、连线编排，支持本地执行或一键推送调度。

<p align="center">
  <img src="docs/images/data-dev.jpg" alt="数据开发任务：按业务域和引擎分组" width="920" />
</p>

<p align="center">
  <img src="docs/images/data-dag.jpg" alt="数据开发 DAG：拖拽连线与执行历史" width="920" />
</p>

### 指标口径

统一维护实时 Doris 指标视图和离线 Hive / MySQL 口径，带业务术语、SQL 示例和行级权限策略。

<p align="center">
  <img src="docs/images/metrics.jpg" alt="指标口径中心：实时与离线指标列表" width="920" />
</p>

### 模型训练与 BI 看板

线性模型、树模型和 Boosting 都可以训，记录指标和特征重要性。看板从数据表生成，可放指标卡、趋势、对比和构成。

<p align="center">
  <img src="docs/images/train.jpg" alt="模型训练任务列表" width="920" />
</p>

<p align="center">
  <img src="docs/images/bi.jpg" alt="BI 看板列表" width="920" />
</p>

### 智能问数与洞察

用自然语言问指标，经口径校验后返回图表和可展开 SQL。训练完成后，也可按评估指标和特征重要性生成可回溯的洞察报告。

<p align="center">
  <img src="docs/images/ask.jpg" alt="智能问数：退款金额口径与查询结果" width="920" />
</p>

## 快速开始

需要 Python 3.12 和 Node.js。本机如果有 Conda 环境 `data-analysis`，用它，里面已经带上 XGBoost、LightGBM 和 CatBoost。

```bash
conda activate data-analysis
cd backend
pip install -r requirements.txt
python app.py
```

另开一个终端：

```bash
cd frontend
npm install
npm run dev
```

浏览器打开 http://127.0.0.1:3001 。后端在 http://127.0.0.1:5000 。

不配置数据库时，启动会在 `storage/duck_insight.sqlite` 建库、建表，并写入默认管理员。这个文件、上传的数据和训练产物都不进仓库。

## Docker

服务器上只需要 Docker。在 `docker` 目录执行：

```bash
cp .env.example .env
docker compose up -d --build
```

浏览器打开 `http://服务器IP:8080`。容器里默认也是 SQLite，数据在卷 `duck-insight-data`。第一次构建会安装 PyTorch 和几个 Boosting 库，镜像比较大。

要用已有 MySQL，把 `.env` 里的 `DB_ENGINE` 改成 `mysql`，并填上主机、库名和账号。数据库在宿主机上时，`MYSQL_HOST` 填宿主机 IP。

## 数据库

| 变量 | 作用 |
| --- | --- |
| `DB_ENGINE` | 留空或 `sqlite` 时使用 SQLite。设为 `mysql` 时连接 MySQL |
| `MYSQL_HOST` | MySQL 地址。不填就继续用 SQLite |
| `MYSQL_PORT` | 默认 `3306` |
| `MYSQL_DATABASE` | 默认 `insight_forge` |
| `MYSQL_USER` / `MYSQL_PASSWORD` | MySQL 账号 |

本机也可以不设环境变量，把连接写在 `backend/db.local.json`。这个文件已在 `.gitignore` 里。

外部数据源仍然可以是 MySQL、Hive 或 Doris。平台自己的元数据库才会在 SQLite 和 MySQL 之间切换。

## 目录

```text
backend/     Flask API、探查、数仓工厂、训练、问数和 RAG
frontend/    Vue 3 + Element Plus 界面
mcp_server/  供 LangGraph 与外部 Agent 调用的 MCP 工具
docker/      前端 Nginx 和后端两个容器
dataset/     随仓库附带的小时级样例表
db/          表结构
docs/        界面截图
storage/     运行后的数据库、上传文件和模型，不进仓库
```

## 默认账号

`admin` / `admin123`。部署到别人能访问的机器上之后，先改掉这个密码。大模型密钥写在「LLM 配置」和「提示词模板」里，加密保存在数据库中，不要把 `storage/` 提交上去。
