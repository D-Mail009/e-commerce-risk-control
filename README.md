# 电商风险控制系统

第一阶段实现登录、登出、当前用户查询（API-01 至 API-03），以及请求追踪、异常响应、数据库事务和角色权限控制。六个一级页面与规则编辑页目前提供受权限控制的入口，尚未接入业务数据。

## 本地环境

在项目根目录打开 PowerShell。使用 Python 3.11、MySQL 8.0、Node.js 和 npm。本机验证版本为 Python 3.11.18、MySQL 8.0.45、Node.js 20.20.2、npm 11.21.0。后端直接依赖版本见 [requirements.txt](backend/requirements.txt)，前端版本见 [package-lock.json](frontend/package-lock.json)。

首次安装时，若项目尚无 .venv，先用 Python 3.11 执行 `python -m venv .venv`。本机已有可用虚拟环境，可直接使用。

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
Set-Location frontend
npm.cmd ci
Set-Location ..
```

## 启动

后端只读环境变量，不会自动执行数据库初始化。请使用已经按定稿结构建表并导入账号的库。运行账号在本阶段需要查询 users 和更新其 token_version、updated_at 的权限。**原始 schema.sql 包含删表语句，init_db.py 会执行这些语句，已有数据的环境请勿运行。** 无需现有数据库凭据也可执行下方独立集成测试。

在第一个终端中设置连接信息。DB_HOST、DB_PORT、DB_NAME 默认分别为 127.0.0.1、3306、risk_control。示例生成的 JWT 密钥仅在当前终端生效，重新生成将使之前签发的令牌无效。

```powershell
$env:DB_USER = Read-Host 'MySQL 运行账号'
$env:DB_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'MySQL 密码' -AsSecureString)).Password
$env:JWT_SECRET = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

在另一个终端从根目录启动前端。

```powershell
Set-Location frontend
npm.cmd run dev -- --strictPort
```

打开 [登录页](http://127.0.0.1:5173/login) 或 [接口文档](http://127.0.0.1:8000/docs)。Vite 将 /api 转发到本机 8000 端口。

演示种子中的四个账号初始密码均为 `123456`，仅用于本地演示。登录令牌默认有效期为 8 小时。退出后，同一账号的所有旧令牌都会失效。

| 账号 | 角色 | 首页 | 可见菜单 |
| --- | --- | --- | --- |
| reviewer_a、reviewer_b | 风控审核员 | /workbench | 大盘、审核工作台、仿真 |
| strategist_a | 风控策略师 | /dashboard | 大盘、策略与规则、仿真 |
| admin_a | 系统管理员 | /dashboard | 大盘、审计、系统与账号 |

## 测试

从项目根目录运行。默认 pytest 不连接数据库，两个开关分别启用独立 MySQL 集成测试和浏览器联调。二者均要求 PATH 中可找到 mysqld。每次使用随机端口和新临时目录，仅向独立实例执行建库、建表和预置数据插入，结束后关闭实例并释放临时目录。浏览器测试还要求 8000、5173 端口空闲，并安装 Chrome，可用 CHROME_PATH 指定可执行文件。

```powershell
$env:TEST_MYSQL = '1'
$env:TEST_BROWSER = '1'
.\.venv\Scripts\python.exe -B -m pytest -q backend
Set-Location frontend
npm.cmd test
npm.cmd run build
```

## 设计差异处理

- API-01 保留接口契约和服务层约定的 token_type 字段。API-02 按同两份文档返回 data 为 null。路由详设的摘要省略 token_type，并将登出结果写为 logged_out。
- 按后端核心详设 D-03，连接池使用借出探活和 maxusage 重建。POOL_RECYCLE_SECONDS 保留配置，不按连接年龄主动淘汰。
- 登录副标题和停用提示采用 PRD V1.6 第 7.1 节。根路由名采用前端详设的 Root，组件使用 MainLayout。页面文件名采用 UI 第 3 节与前端详设第 12.2 节。
