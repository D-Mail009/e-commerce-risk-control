# 电商风险控制系统

以 PRD V1.6 为业务基准。前四阶段已实现 37 个接口和 6 个一级业务页。第五阶段已完成三类样本冻结、离线效果指标计算、功能回归和[逐项验收记录](reports/acceptance.md)。本次范围只含功能验证。独立模拟集默认组拦截率 89.50%，低于 90% 目标，误杀率 1.50%，符合 ≤ 5% 的目标。详见[效果报告](reports/final-v1/metrics.md)。

| 已实现接口 | 功能 | 权限 |
| --- | --- | --- |
| API-01～03 | 登录、登出、当前身份 | 登录公开，其他需登录 |
| API-04 | 五类事件接入、14 项特征、规则求值、名单优先级、案件创建与合并、业务单据联动 | 三种角色均可 |
| API-05～07 | 队列、案件详情、逐事件快照、一跳图谱、案件审计轨迹 | 风控审核员 |
| API-08～10 | 显式认领、释放、常规处置与勾选主体加黑 | 风控审核员 |
| API-11～14 | 重开复核、改判、恢复续办、黑名单确认、手动归档 | 风控审核员 |
| API-15～16 | 输入特征仿真、历史样本快照 | 风控审核员、风控策略师 |
| API-17～18 | 业务态势、降级监控 | 三种角色均可 |
| API-19～26 | 规则查询与编辑、启停、版本历史、阈值查询与调整 | 风控策略师 |
| API-27～32 | 黑白灰名单、模板下载、CSV 和 XLSX 整批校验与导入 | 风控策略师 |
| API-33～35 | 全局审计查询、详情、哈希链校验 | 系统管理员 |
| API-36～37 | 只读查看预置账号、系统运行参数 | 系统管理员 |

事件按 `event_no` 幂等。同号同内容返回已提交结果，同号异内容返回 `20001`，判定中返回 `40003`。接入受理、正常判定、故障兜底各有独立事务。判定超时或异常时，登录、领券、下单降级放行，支付和售后转人审。规则变更、阈值调整、黑名单移出和名单导入与审计记录在同一事务提交。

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

后端从环境变量读取配置，不会自动初始化数据库。请使用已按定稿结构建表并载入种子数据的库。**原始 schema.sql 包含删表语句，init_db.py 会执行这些语句，已有数据的环境请勿运行。** 下方独立集成测试无需现有数据库凭据。

后端账号需要查询相关表，更新 users 的 token_version 和 updated_at，写入设备、登录历史、订单、领券、售后、事件、命中证据、案件、案件动作、恢复批次与明细、规则版本及名单，更新阈值和审计链头。audit_log 仅需查询和插入权限。演示脚本另需插入 buyers 和 devices 的权限。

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

## 本地演示与回放

从根目录执行。预览只计算批次和数量，无需登录或连接数据库。

```powershell
.\.venv\Scripts\python.exe -B scripts\simulate_events.py --history 5000 --fixture demo --dry-run
```

**以下命令会追加真实记录，请仅在独立演示库运行。** 脚本终端的 DB_HOST、DB_PORT、DB_NAME 须与后端指向同一本地演示库，并设置 DB_USER、DB_PASSWORD。脚本默认访问本机 8000 端口，使用 admin_a 和种子密码登录，可用 DEMO_API_PORT、DEMO_PASSWORD 覆盖。每次执行生成独立批次，仅直接插入设备和买家注册事实，业务事件按时间依次通过 API-04 提交。中断后已提交的事件会保留。

```powershell
.\.venv\Scripts\python.exe -B scripts\simulate_events.py --scenario history --history 5000
.\.venv\Scripts\python.exe -B scripts\simulate_events.py --scenario all --fixture demo
.\.venv\Scripts\python.exe -B scripts\simulate_events.py --scenario fault --fault timeout
.\.venv\Scripts\python.exe -B scripts\simulate_events.py --scenario fault --fault exception
```

`--history` 可为场景追加最多 10,000 条历史事件，单独使用 history 场景时数量须大于零。默认 all 包含以下五种场景，也可分别用 `--scenario` 选择。期望值以初始规则、阈值和名单为准。

| 场景 | 核对点 |
| --- | --- |
| coupon | 同设备四次领券依次为 30、65、100、100 分 |
| refund | 同地址历史退款后，14:10 和 14:35 两次申请均为 70 分，合并为一案 |
| shared | 预置共享 IP 命中黑名单，150 元券被自动拦截 |
| review20 | 同一用户连续 20 次人审合并为一案 |
| reject20 | 同一用户连续 20 次拦截独立建案 |

`--fixture demo` 额外准备 23 个关联账号和两笔自动拦截的券，分别覆盖有效期内和已过期的情况。脚本会用 reviewer_a 认领并放行本批次 G0 新产生的人审订单，打印可手动归档的案件编号。审核员密码可通过 DEMO_REVIEWER_PASSWORD 设置。用户自行取消订单缺少对应事件或操作接口，脚本不直接改写订单。该恢复分支由独立 MySQL 测试模拟。

故障场景分别在登录、支付注入故障。需在启动演示后端前设置 `$env:FAULT_INJECT_ENABLED = 'true'`，默认关闭时忽略注入参数。测试结束后关闭该开关并重启演示后端。

## 审核工作台验收

1. 使用 reviewer_a 打开 [审核工作台](http://127.0.0.1:5173/workbench)。按本批次编号搜索，点开案件只读查看。点击「开始审核」才会认领，退出登录不会自动释放。
2. 在退款合并案切换两条事件，分别核对 2,500 元和 1,800 元的单据及判定依据。提交处置时核对受影响事件数。加黑只能选择页面图谱中的主体。
3. 搜索本批次的 `-G0` 账号，核对图谱的四种关系、20 个节点上限和放大查看功能。已处置案件可手动归档，归档是终态。
4. 在共享 IP 自动拦截案上由 reviewer_a 重开，再切换 reviewer_b 认领并改判放行。确认恢复 150 元券。黑名单默认保留，选中移出将改变后续判定，请仅在独立演示库操作。
5. 恢复中断后，从案件详情继续业务恢复。已落库的恢复项不会重复执行。仍有未完成的恢复批次或待确认名单时不能归档。失败项保留原因，供线下协调。归档后通过「全部（含已归档）」查看恢复结果和审计轨迹。

## 第四阶段页面核对

1. 用 reviewer_a 打开[大盘](http://127.0.0.1:5173/dashboard)，切换今日、近 7 天和近 30 天，点击待审核案件数进入工作台。自动刷新默认关闭，可选 5、10、30 秒，页面隐藏时暂停。要核对降级监控，请在独立演示库按上文执行故障场景。
2. 用 strategist_a 打开[事件仿真](http://127.0.0.1:5173/simulation)。手动选择领券，注册时长填 2 小时，开启代理或机房 IP，设备 24 小时注册人数和 1 小时领券次数都填 3，其他值保持默认。初始规则下未命中名单时，三条规则合计 100 分，结论为拦截。切换到历史样本后可用已保存的特征和当前生效策略重新判定。仿真页演练超时或异常无需开启故障注入，不建案、不写事件流水、不计入大盘。
3. 在[策略与规则](http://127.0.0.1:5173/strategy)查看阈值、规则版本和名单。**请仅在独立演示库试改策略**。同一规则打开两个编辑页，先在一页保存，再提交另一页。出现版本冲突后，可保留本地编辑或加载最新版本。名单导入可先用包含非法手机号的文件核对行级错误与整批拒绝。
4. 用 admin_a 打开[审计中心](http://127.0.0.1:5173/audit)，核对策略变更前后字段并校验哈希链。打开[系统与账号](http://127.0.0.1:5173/system)，核对四个预置账号、特征窗口、响应时限和兜底策略。

### 大盘统计口径

- 时间范围按北京时间自然日计算，包含今天。今日趋势按小时展示，近 7 天和近 30 天按天展示，缺失区间补零。事件按发生时间统计，自动拦截案件按建案时间统计。待审核案件数和最近 20 条已判定事件取全局数据。
- 拦截率使用首次判定。每条规则的拦截占比取该规则命中且首次判定为拦截的去重事件数，除以窗口内全部首次拦截事件数。分母为零时显示 0。同一事件可以命中多条规则，各规则占比不能相加。
- 预估挽回金额累计当前结论为拦截的事件标的金额，排除待审核和审核中的案件。所有效果指标仅用于模拟环境。

## 功能回归

在根目录执行以下命令。MySQL 和 Chrome 测试使用随机端口及临时目录。需将 mysqld 加入 PATH，Chrome 位置可用 CHROME_PATH 指定。命令明确排除含响应耗时检查的历史回放。

```powershell
$env:TEST_MYSQL = '1'
$env:TEST_BROWSER = '1'
$env:TEST_HISTORY = '0'
.\.venv\Scripts\python.exe -B -m pytest -q backend --ignore=backend/tests/test_history.py
Set-Location frontend
npm.cmd test
npm.cmd run build
Set-Location ..
```

## F-34 离线指标

在项目根目录执行以下命令，用独立临时库的种子策略核对调试集与演示集。去掉 `--seed` 可使用已配置 MySQL 的当前策略。脚本在只读事务中一次性获取规则和阈值，关闭连接后直接调用实时判定使用的求值器。按概要设计固定人审阈值 60，仅切换拦截阈值 70、80、90。人审配置不符时中止，不会改库。

```powershell
.\.venv\Scripts\python.exe -B scripts/eval_metrics.py --seed --operations reports/operations.json
Get-Content -Encoding utf8 reports/final-v1/metrics.md
```

- [冻结样本](datasets/v1)按编号隔离，调试集 600 条、独立集 400 条、演示集 60 条。生成器按场景预标注，三个集合使用不同随机种子。场景与特征分布为合成设定，包含校园共享 IP、家庭共用设备和大促正常高频下单。它们共享场景生成方法，结果仅适用于模拟环境。
- `scripts/freeze_samples.py` 只向不存在的目录生成样本。分组、顺序、标签、14 项特征和名单命中由 manifest 摘要校验。独立集的 `--final` 验证已完成，[封存结果](reports/final-v1/results.json)含策略快照和数据摘要。已有结果时拒绝再次执行。调参限用调试集。
- [运营资料](reports/operations.json)来自单独的临时实例，包含操作清单、审计匹配字段、规则前后快照及本周案件。可通过设置 `EXPORT_OPERATIONS` 为新的文件路径并单独运行 `backend/tests/test_operations.py` 生成新批次。缺资料或分母为零会注明不可计算。

## 可选历史回放（含耗时检查，本次未执行）

从根目录运行。默认 pytest 不连接数据库。以下三个开关可独立启用，分别运行 MySQL 集成测试、Chrome 联调和 5,089 条 HTTP 回放。三者均要求 PATH 中可找到 mysqld。测试在随机端口启动独立临时实例，仅在该实例建库、建表、插入种子和运行测试，结束后关闭实例并释放临时目录。浏览器联调还需安装前端依赖和 Chrome，可用 CHROME_PATH 指定可执行文件。联调与回放使用动态端口，可与本地开发服务同时运行。

```powershell
$env:TEST_MYSQL = '1'
$env:TEST_BROWSER = '1'
$env:TEST_HISTORY = '1'
.\.venv\Scripts\python.exe -B -m pytest -q backend
Set-Location frontend
npm.cmd test
npm.cmd run build
```

Chrome 测试覆盖三种角色的登录与越权拦截、双人复核与归档、大盘切换、手动和历史样本仿真、阈值保存、规则版本冲突、名单移出与导入校验、审计验链及系统只读展示。历史回放结束后，对列表、20 条事件的合并案详情、20 节点的关联案详情分别请求 20 次，核对本机 HTTP P95。单独查看统计可执行 `$env:TEST_HISTORY='1'`，从根目录运行 `.\.venv\Scripts\python.exe -B -m pytest -s -q backend/tests/test_history.py`。

## 设计差异处理

- API-01 保留接口契约和服务层约定的 token_type 字段。API-02 按同两份文档返回 data 为 null。路由详设的摘要省略 token_type，并将登出结果写为 logged_out。
- 按后端核心详设 D-03，连接池使用借出探活和 maxusage 重建。POOL_RECYCLE_SECONDS 保留配置，不按连接年龄主动淘汰。
- 登录副标题和停用提示采用 PRD V1.6 第 7.1 节。根路由名采用前端详设的 Root，组件使用 MainLayout。页面文件名采用 UI 第 3 节与前端详设第 12.2 节。
- 判定预算按 PRD 第 8.1 节的“超过 3 秒”处理，恰好 3 秒仍在预算内。历史订单的 created_at、ordered_at 均使用事件发生时间，以符合概要设计的特征窗口口径。
- 名单新增按接口契约返回 list_entry 与 reactivated，编辑和移出返回完整条目。只允许移出生效条目，按 PRD 第 8.14 节仅黑名单移出写对应审计。导入兼容带标准表头或无表头的五列文件。
- 审计详情按接口契约返回 before_json、after_json、record_hash 等字段，验链失败通过 first_bad_seq 定位首个异常序号。
- API-07 响应字段表写倒序，处理步骤和仓储详设写正序。案件时间线按创建时间和 ID 正序，全局审计保持倒序。
- API-11 重开原因按契约、路由详设及表结构支持 2～255 字。API-14 同一归档人同轮重放返回首次结果，其他人对已归档案件操作返回 30007。
- 黑名单确认依 UI 定稿使用移出勾选框，默认不勾选。提交时将所有候选分别转换为 keep 或 remove，并二次确认移出清单。审核员查看案件审计仅使用 API-07 的摘要字段，不调用管理员专属接口。
- API-15 按契约要求完整提供 14 项特征，基础信息可选。契约将基础信息描述为仅展示，PRD 要求仿真检查名单。按服务详设仅将用户编号、设备、IP 及订单或售后编号关联的收货电话和地址用于名单核对。金额仅展示。样本编号只标识来源，不重算滑动窗口，也不接受客户端替换规则或阈值。
- API-17 顶层字段按接口契约返回，趋势按 PRD 第 7.2 节展示事件量柱形和拦截率折线。API-18 路由详设省略了 PRD 要求的事件类型筛选与时间排序，保留原默认行为并支持可选的 event_type 和 sort_order（asc 或 desc）。买家关联使用实际表字段 risk_event.user_id。
