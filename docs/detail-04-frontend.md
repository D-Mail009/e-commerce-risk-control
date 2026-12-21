# docs/detail-04-frontend.md

> 对应上游：PRD V1.6 / UI V1.3 / module-design V1.2 / api-contract V1.2

## 目录

* [0. 前端实现总则](#0-前端实现总则)
* [1. 入口（`main.js`、`App.vue`）](#1-入口mainjsappvue)
* [2. `router/index.js`](#2-routerindexjs)
* [3. stores（`authStore.js`、`dashboardStore.js`）](#3-storesauthstorejsdashboardstorejs)
* [4. api 层（`client.js` + 8 个模块，覆盖 36 个接口）](#4-api-层clientjs--8-个模块覆盖-36-个接口)
* [5. composables（`usePolling.js`、`usePermission.js`、`useFormat.js`）](#5-composablesusepollingjsusepermissionjsuseformatjs)
* [6. 公共组件（8 个）](#6-公共组件8-个)
* [7. 页面私有组件（5 个）](#7-页面私有组件5-个)
* [8. `layouts/MainLayout.vue`](#8-layoutsmainlayoutvue)
* [9. pages（9 个页面）](#9-pages9-个页面)
* [10. `mock/` 与联调约定](#10-mock-与联调约定)
* [11. 页面状态 ↔ 接口映射总表](#11-页面状态--接口映射总表)
* [12. 自检表与偏差 / 缺口记录](#12-自检表与偏差--缺口记录)

---

## 0. 前端实现总则

### 0.1 技术栈与依赖白名单

* **运行时依赖**：`vue`、`vue-router`、`pinia`、`axios`、`element-plus`、`@element-plus/icons-vue`、`echarts`。
* **开发依赖**：`vite`、`@vitejs/plugin-vue`。
* **包管理**：仅使用 `npm`。
* **组件库引入**：Element Plus 全量引入，不使用按需引入插件；图标通过 `@element-plus/icons-vue` 注册。
* **禁止事项**：不使用任何未列入白名单的库或工程化工具（禁止引入类型检查编译器、第三方图布局引擎、旧版状态库、原子化 CSS 框架、其他 UI 库、日期处理库、工具函数库、代码格式化与校验插件、实时长连接协议）。前端不写业务推导逻辑，不自行计算风险分值，不在前端生成业务编号；`round_no`、`version`、`confirm_batch_id` 等字段一律来自后端返回值或按契约原样回传。

### 0.2 目录分层职责

```text
frontend/src/
├── main.js              # 应用挂载、插件与全局样式注册
├── App.vue              # 根组件，承载 RouterView
├── router/index.js      # 10 条路由定义、meta.roles、全局前置守卫
├── stores/              # Pinia 全局状态（authStore、dashboardStore）
├── api/                 # Axios 实例（client.js）与 8 个业务接口模块
├── composables/         # 无状态/可复用组合式函数（轮询、权限、格式化）
├── components/          # 8 个跨页面公共组件
├── page-components/     # 5 个页面私有业务组件
├── layouts/             # 主框架布局（MainLayout.vue）
├── pages/               # 9 个路由页面（命名严格以 ui.md §3 为准）
├── mock/                # 开发期本地联调模拟数据
└── styles/              # 全局变量与基础重置样式（引用 ui.md 规范）
```

### 0.3 命名规则与通用约定

1. **文件命名**：组件与页面使用 `PascalCase.vue`，脚本模块使用 `camelCase.js`，纯 JavaScript 编写。
2. **响应信封解包与错误处理**：后端统一返回 `{ code, message, data, request_id }`。`api/client.js` 在 HTTP 200 且 `code === 0` 时直接返回 `data`；`code !== 0` 时抛出 `ApiError` 并弹出 `ElMessage.error(message)`。
3. **鉴权头注入**：所有受保护接口由请求拦截器从 `authStore.token` 读取并注入 `Authorization: Bearer <token>`；不手工生成 `request_id`。
4. **权限与菜单**：按钮禁用与菜单 `v-if` 显隐统一调用 `usePermission`，角色来源仅为 `authStore.role`（来自 API-01 / API-03 后端返回），不得新增前端本地权限来源。
5. **路由守卫**：守卫仅读取 `authStore`，不直接读取 `localStorage`。
6. **状态管理**：全局状态仅保留登录态（`authStore`）与大盘轮询偏好（`dashboardStore`）；其余页面筛选、分页、弹窗与表单均为页面本地 `state`。
7. **格式化与脱敏**：金额、时间、手机号脱敏以及状态/决策/风险等级中文映射统一经 `useFormat.js` 与常量表输出；时间字符串直接使用后端返回的北京时间 `YYYY-MM-DD HH:mm:ss`。
8. **图表约定**：所有 ECharts 图表必须包裹在 `ChartCard.vue` 中，统一处理容器 `resize`、骨架屏与空态；组件卸载前调用 `chart.dispose()`。
9. **弹窗约定**：全部二次确认（处置、重开、归档、释放、启停规则、阈值修改、移出名单、导入提交）统一复用 `ConfirmDialog.vue`；审计详情对比复用 `AuditDetailDialog.vue`。
10. **轮询约定**：大盘自动刷新统一使用 `usePolling.js`，严禁在页面内裸写 `setInterval`。
11. **四态约定**：每个数据驱动页面均须明确实现 `loading`（骨架屏/加载态）、`empty`（无数据提示）、`error`（错误提示与重试按钮）、`403`（无权限跳 `/403`）。
12. **样式与布局引用**：布局栅格、配色、字号、间距、表格列与筛选项取值一律引用 `ui.md` 对应章节号，本文档不重复抄写布局图与组件样式原文。

---

## 1. 入口（`main.js`、`App.vue`）

### 1.1 `main.js`

| 函数 / 步骤 | 签名 / 顺序 | 职责 |
| :--- | :--- | :--- |
| 应用创建 | `createApp(App)` | 创建 Vue 应用实例 |
| 插件注册 | `app.use(createPinia())` → `app.use(router)` → `app.use(ElementPlus)` | 先注册 Pinia 再注册 Router（确保守卫可访问 `authStore`），全量引入 Element Plus |
| 样式引入 | `import 'element-plus/dist/index.css'` → `import './styles/index.css'` | 先引入组件库样式，再引入全局覆写样式 |
| 图标注册 | 遍历 `@element-plus/icons-vue` 挂载全局图标 | 供菜单与按钮按名引用 |
| 登录态恢复 | 若存在本地 token，挂载前或守卫首次进入时调 `authStore.fetchMe()` | 刷新页面后恢复用户信息 |
| 挂载 | `app.mount('#app')` | 挂载至根节点 |

### 1.2 `App.vue`

* **props**：无。
* **emits**：无。
* **本地 state**：无。
* **computed**：无。
* **生命周期**：`onMounted` 不发起业务请求（由路由守卫与各页面自行触发）。
* **事件处理函数**：无。
* **调用的 api 函数**：无。
* **状态映射**：无（仅渲染 `<router-view />` 与 Element Plus 全局 `el-config-provider` 中文语言包配置）。

---

## 2. `router/index.js`

### 2.1 导出清单

| 名称 | 签名 | 职责 |
| :--- | :--- | :--- |
| `router` | `createRouter({ history: createWebHistory(), routes })` | 导出路由实例供 `main.js` 注册 |
| `getDefaultPathByRole` | `(role: string) => string` | 返回角色默认落点（`reviewer` → `/workbench`；`strategist` / `admin` → `/dashboard`） |

### 2.2 路由表（10 条，严格对齐 `ui.md §3`）

| 序号 | Path | Name | 组件 | `meta.requiresAuth` | `meta.roles` | `meta.title` |
| :---: | :--- | :--- | :--- | :---: | :--- | :--- |
| 1 | `/login` | `Login` | `LoginPage.vue` | `false` | 公开 | 登录 |
| 2 | `/` | `Root` | 重定向（守卫分流） | `true` | 全部已登录 | 首页 |
| 3 | `/403` | `Forbidden` | `ForbiddenPage.vue` | `true` | 全部已登录 | 无权限 |
| 4 | `/dashboard` | `Dashboard` | `DashboardPage.vue` | `true` | `['reviewer', 'strategist', 'admin']` | 态势大盘 |
| 5 | `/workbench` | `Workbench` | `WorkbenchPage.vue` | `true` | `['reviewer']` | 审核工作台 |
| 6 | `/strategy` | `Strategy` | `StrategyPage.vue` | `true` | `['strategist']` | 策略中心 |
| 7 | `/strategy/rule/edit/:ruleCode?` | `RuleEdit` | `RuleEditPage.vue` | `true` | `['strategist']` | 规则编辑 |
| 8 | `/simulation` | `Simulation` | `SimulationPage.vue` | `true` | `['reviewer', 'strategist']` | 事件仿真 |
| 9 | `/audit` | `Audit` | `AuditPage.vue` | `true` | `['admin']` | 审计中心 |
| 10 | `/system` | `System` | `SystemPage.vue` | `true` | `['admin']` | 系统配置 |

> `/dashboard` \~ `/system` 均作为 `MainLayout.vue` 的子路由挂载；`/login`、`/403` 独立渲染。

### 2.3 全局前置守卫三条规则

1. **未登录拦截**：若 `to.meta.requiresAuth` 为真且 `!authStore.isLoggedIn`，跳转 `/login?redirect=<to.fullPath>`。
2. **角色越权拦截**：若已登录且 `to.meta.roles` 存在、但不包含 `authStore.role`，跳转 `/403`。
3. **默认落点分流**：若已登录且访问 `/login` 或 `/`，按 `getDefaultPathByRole(authStore.role)` 重定向（`reviewer` → `/workbench`，`strategist` / `admin` → `/dashboard`）。

* **滚动与标题**：`scrollBehavior` 默认返回 `{ top: 0 }`；`router.afterEach` 将 `document.title` 设为 `${to.meta.title} - 电商风控平台`。

---

## 3. stores（`authStore.js`、`dashboardStore.js`）

### 3.1 `stores/authStore.js`

| 导出成员 | 类型 / 签名 | 职责 |
| :--- | :--- | :--- |
| `token` | `state: string` | 从 `localStorage.getItem('risk_token')` 初始化（手写持久化） |
| `user` | `state: object \| null` | 当前登录用户对象（`user_id`, `username`, `display_name`, `role`, `status`） |
| `role` | `getter: string` | 返回 `user?.role \|\| ''` |
| `isLoggedIn` | `getter: boolean` | 返回 `Boolean(token)` |
| `login(username, password)` | `async action` | 调 API-01；写入 `token` 与 `user` 并持久化 `localStorage`；按角色默认落点跳转 |
| `fetchMe()` | `async action` | 调 API-03；刷新页面后恢复 `user`；失败则清空登录态并跳 `/login` |
| `logout()` | `async action` | 调 API-02；无论接口成功或失败，均清空 `token` / `user`、`localStorage` 并跳 `/login` |
| `clearSession()` | `action` | 同步清除内存与 `localStorage` 中的登录态 |

### 3.2 `stores/dashboardStore.js`

| 导出成员 | 类型 / 签名 | 职责 |
| :--- | :--- | :--- |
| `refreshInterval` | `state: number` | 自动刷新间隔秒数：`0`（关闭）/ `5` / `10` / `30`，默认 `0` |
| `activeTab` | `state: string` | 当前标签页：`'overview'`（业务态势）/ `'degrade'`（降级监控） |
| `lastUpdatedAt` | `state: string` | 最近一次成功刷新时间（展示用字符串） |
| `setRefreshInterval(sec)` | `action` | 更新 `refreshInterval` |
| `setActiveTab(tab)` | `action` | 更新 `activeTab` |
| `markUpdated(timeStr)` | `action` | 更新 `lastUpdatedAt` |

---

## 4. api 层（`client.js` + 8 个模块，覆盖 36 个接口）

> **API-04（`POST /api/events/ingest`）不在前端封装**：契约规定该接口由造数脚本使用 `admin_a` 令牌调用，不向前端页面暴露。前端封装其余 36 个接口（36 + 1 = 37 全覆盖）。

### 4.1 `api/client.js`

| 导出成员 | 签名 | 职责 |
| :--- | :--- | :--- |
| `ApiError` | `class ApiError extends Error` | 携带 `code`、`message`、`data`、`requestId` 四个字段 |
| `http` | `axios.create({ baseURL: '/api', timeout: 10000 })` | 统一请求实例（不写死后端地址、不配置 CORS） |

* **请求拦截器要点**：从 `authStore` 读取 `token`，非空时写入 `Authorization: Bearer <token>`；不手工生成 `request_id`。
* **响应拦截器要点**：
  1. HTTP 200 且响应体 `code === 0` → 直接返回 `res.data.data`（页面拿到的是业务 `data` 本身）。
  2. `code !== 0` → 从响应头读取 `X-Request-Id` 写入 `ApiError.requestId`，弹出 `ElMessage.error(message)`，并抛出 `ApiError`。
  3. HTTP 401 → 调用 `authStore.clearSession()` 并跳转 `/login`。
  4. HTTP 403 → 跳转 `/403`。
  5. HTTP 404 / 500 / 其它网络异常 → 弹出后端 `message` 或通用网络错误提示，统一返回 rejected Promise 供调用方进入 `error` 态。
* **特殊响应处理**：
  * `downloadTemplate()`（API-32）传 `responseType: 'blob'`：成功时返回 blob 并从响应头 `Content-Disposition` 解析文件名（`list-import-template.csv`）；失败时后端仍返回 JSON 信封，需先用 `await blob.text()` 读取并 `JSON.parse` 后再走统一 `ApiError` 提示流程。
  * `importEntries(file)`（API-31）构造 `FormData` 并 `append('file', file)`，**不手动设置 `Content-Type`**（交给浏览器自动带 multipart boundary）。

### 4.2 8 个业务接口模块导出清单（36 个函数）

| API | 文件 | 导出函数（固定名） | method | url（baseURL 已是 `/api`） | 参数 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| API-01 | `api/auth.js` | `login(data)` | POST | `/auth/login` | `{username, password}` |
| API-02 | `api/auth.js` | `logout()` | POST | `/auth/logout` | 无 |
| API-03 | `api/auth.js` | `getMe()` | GET | `/auth/me` | 无 |
| API-05 | `api/cases.js` | `listCases(params)` | GET | `/cases` | `quick_view, status, source, risk_level, event_type, keyword, trigger_time_start, trigger_time_end, page, page_size` |
| API-06 | `api/cases.js` | `getCaseDetail(caseNo)` | GET | `/cases/{caseNo}` | 路径 `caseNo` |
| API-07 | `api/cases.js` | `listCaseAuditTrail(caseNo, params)` | GET | `/cases/{caseNo}/audit-trail` | `page, page_size` |
| API-08 | `api/cases.js` | `claimCase(caseNo, data)` | POST | `/cases/{caseNo}/claim` | `{round_no}` |
| API-09 | `api/cases.js` | `releaseCase(caseNo, data)` | POST | `/cases/{caseNo}/release` | `{round_no, release_reason?}` |
| API-10 | `api/cases.js` | `disposeCase(caseNo, data)` | POST | `/cases/{caseNo}/dispose` | `{round_no, conclusion, reason, blacklist_targets?}` |
| API-11 | `api/cases.js` | `reopenCase(caseNo, data)` | POST | `/cases/{caseNo}/reopen` | `{round_no, reason}` |
| API-12 | `api/cases.js` | `reverseCase(caseNo, data)` | POST | `/cases/{caseNo}/reverse` | `{round_no, conclusion, reason}` |
| API-13 | `api/cases.js` | `confirmBlacklist(caseNo, data)` | POST | `/cases/{caseNo}/blacklist-confirm` | `{confirm_batch_id, items:[{list_entry_id, decision}]}` |
| API-14 | `api/cases.js` | `archiveCase(caseNo, data)` | POST | `/cases/{caseNo}/archive` | `{round_no, reason?}` |
| API-15 | `api/simulate.js` | `runSimulation(data)` | POST | `/simulate` | `{event_type, event_basic, features, sample_event_no?, simulate_fault?}` |
| API-16 | `api/simulate.js` | `listSamples(params)` | GET | `/simulate/samples` | `event_type, keyword, page, page_size` |
| API-17 | `api/dashboard.js` | `getOverview(params)` | GET | `/dashboard/overview` | `time_range` |
| API-18 | `api/dashboard.js` | `getDegrade(params)` | GET | `/dashboard/degrade` | `time_range, event_no, fault_type, fallback_action, page, page_size` |
| API-19 | `api/rules.js` | `listRules(params)` | GET | `/rules` | `keyword, event_type, enabled, page, page_size` |
| API-20 | `api/rules.js` | `getRule(ruleId)` | GET | `/rules/{ruleId}` | 路径 `ruleId` |
| API-21 | `api/rules.js` | `createRule(data)` | POST | `/rules` | `{rule_code, rule_name, event_type, conditions, score, change_reason, verify_method}` |
| API-22 | `api/rules.js` | `updateRule(ruleId, data)` | PUT | `/rules/{ruleId}` | `{version, rule_name, event_type, conditions, score, change_reason, verify_method}` |
| API-23 | `api/rules.js` | `toggleRule(ruleId, data)` | POST | `/rules/{ruleId}/toggle` | `{enabled, change_reason, verify_method}` |
| API-24 | `api/rules.js` | `listRuleVersions(ruleId, params)` | GET | `/rules/{ruleId}/versions` | `page, page_size` |
| API-25 | `api/rules.js` | `getThresholds()` | GET | `/thresholds` | 无 |
| API-26 | `api/rules.js` | `updateThresholds(data)` | PUT | `/thresholds` | `{version, review_threshold, reject_threshold, change_reason, verify_method}` |
| API-27 | `api/lists.js` | `listEntries(params)` | GET | `/lists` | `list_type, dimension, effective_status, keyword, page, page_size` |
| API-28 | `api/lists.js` | `createEntry(data)` | POST | `/lists` | `{list_type, dimension, value, reason, expire_at?}` |
| API-29 | `api/lists.js` | `updateEntry(entryId, data)` | PUT | `/lists/{entry_id}` | `{reason, expire_at?}` |
| API-30 | `api/lists.js` | `removeEntry(entryId, data)` | POST | `/lists/{entry_id}/remove` | `{remove_reason}` |
| API-31 | `api/lists.js` | `importEntries(file)` | POST | `/lists/import` | `FormData` 字段名 `file` |
| API-32 | `api/lists.js` | `downloadTemplate()` | GET | `/lists/import-template` | `responseType: 'blob'` |
| API-33 | `api/audit.js` | `listAuditLogs(params)` | GET | `/audit-logs` | `action_type, operator, object_id, start_time, end_time, page, page_size` |
| API-34 | `api/audit.js` | `getAuditLog(auditId)` | GET | `/audit-logs/{audit_id}` | 路径 `auditId` |
| API-35 | `api/audit.js` | `verifyChain()` | GET | `/audit-logs/verify` | 无 |
| API-36 | `api/system.js` | `listAccounts(params)` | GET | `/system/accounts` | `page, page_size` |
| API-37 | `api/system.js` | `getSystemParams()` | GET | `/system/params` | 无 |

---

## 5. composables（`usePolling.js`、`usePermission.js`、`useFormat.js`）

### 5.1 `composables/usePolling.js`

| 导出函数 | 签名 | 职责 |
| :--- | :--- | :--- |
| `usePolling` | `(fn: () => Promise<any>, options: { intervalMs: Ref<number>, enabled: Ref<boolean> }) => { start, stop, triggerNow }` | 受控定时轮询 |

**核心行为（五条必达）**：
1. **防重叠**：内部维护 `inFlight` 布尔锁；上一次请求未完成时跳过本轮触发。
2. **可见性暂停**：监听 `document.visibilitychange`，`document.hidden` 为真时清除定时器，页面恢复可见后重启。
3. **卸载清理**：在 `onUnmounted` 中清除定时器并移除 `visibilitychange` 监听。
4. **参数变更重启**：`watch([intervalMs, enabled])` 变化时立即停止旧定时器；若 `enabled && intervalMs > 0` 则重新启动。
5. **失败保留旧数据**：`fn()` 抛出异常时仅记录状态/不清空调用方已有数据，由调用方决定是否弹窗提示。

### 5.2 `composables/usePermission.js`

| 导出函数 | 签名 | 职责 |
| :--- | :--- | :--- |
| `hasRole` | `(target: string \| string[]) => boolean` | 判断当前 `authStore.role` 是否命中 |
| `canSee` | `(menuKey: string) => boolean` | 控制侧栏菜单 `v-if` 显隐（按 `ui.md §3` 菜单矩阵） |
| `isReviewer` / `isStrategist` / `isAdmin` | `ComputedRef<boolean>` | 快捷角色布尔计算属性 |

### 5.3 `composables/useFormat.js`

| 导出函数 | 签名 | 职责 |
| :--- | :--- | :--- |
| `formatMoney` | `(val: number \| string) => string` | 千分位 + 两位小数 + `元` |
| `formatTime` | `(str: string \| null) => string` | 原样展示后端返回的北京时间字符串，空值返回 `'-'` |
| `maskPhone` | `(phone: string \| null) => string` | 手机号中间 4 位替换为 `****` |
| `CASE_STATUS_MAP` / `RISK_LEVEL_MAP` / `DECISION_MAP` | 常量映射对象 | 供标签组件与表格统一复用中文文案与 Element Tag 类型 |

---

## 6. 公共组件（8 个）

> 外观配色与文案规则引用 `ui.md §6`，以下仅定义组件契约（props / emits / 插槽 / 内部行为）。

| 组件 | props（名称 / 类型 / 默认） | emits | 插槽 | 内部行为要点 |
| :--- | :--- | :--- | :--- | :--- |
| `CaseStatusTag.vue` | `status: String`（必填） | 无 | 无 | 复用 `CASE_STATUS_MAP` 渲染 `el-tag`；未知值原样回退灰色标签 |
| `RiskLevelTag.vue` | `level: String`（必填） | 无 | 无 | 复用 `RISK_LEVEL_MAP` 渲染高/中/低风险标签 |
| `DecisionTag.vue` | `decision: String`（必填） | 无 | 无 | 复用 `DECISION_MAP` 渲染自动放行/转人审/自动拦截/人工结论标签 |
| `MoneyText.vue` | `amount: [Number, String]`（默认 `0`）、`showUnit: Boolean`（默认 `true`） | 无 | 无 | 调用 `formatMoney`，支持等宽数字展示 |
| `MaskedPhone.vue` | `phone: String`（默认 `''`） | 无 | 无 | 调用 `maskPhone` 输出脱敏手机号 |
| `ChartCard.vue` | `title: String`、`loading: Boolean`（`false`）、`empty: Boolean`（`false`）、`height: String`（`'280px'`） | `resize` | `default`、`extra` | 统一包裹图表容器；内部 `ResizeObserver` 触发 `resize` 事件；`loading` 时显示 `el-skeleton`，`empty` 时显示 `el-empty` |
| `AuditDetailDialog.vue` | `modelValue: Boolean`、`auditLog: Object`（`null`） | `update:modelValue` | 无 | 展示单条审计记录元数据及 `before_json` / `after_json` 结构化对比，纯只读 |
| `ConfirmDialog.vue` | `modelValue: Boolean`、`title: String`、`message: String`、`confirmText: String`（`'确认'`）、`cancelText: String`（`'取消'`）、`loading: Boolean`（`false`） | `update:modelValue`、`confirm`、`cancel` | `default` | 全站统一二次确认弹窗；点击确认抛出 `confirm`，提交期间禁用按钮防止连点 |

---

## 7. 页面私有组件（5 个）

| 组件 | 所属页面 | props（名称 / 类型 / 默认） | emits | 内部行为要点 |
| :--- | :--- | :--- | :--- | :--- |
| `RuleAstEditor.vue` | `RuleEditPage` | `modelValue: Object`（AST JSON）、`readonly: Boolean`（`false`） | `update:modelValue` | 两层条件构建器（组间「或」、组内「且」），最多 2 组、每组 ≤ 5 条、整规则 ≤ 10 条；特征下拉固定 14 个特征 key；运算符随特征类型联动（数值 `> >= < <= ==`、布尔 `==`、枚举 `== in`）；禁止自定义脚本与无限嵌套 |
| `BlacklistConfirmModal.vue` | `WorkbenchPage` | `modelValue: Boolean`、`caseNo: String`、`confirmBatch: Object`、`submitting: Boolean` | `update:modelValue`、`submit` | 展示改判后的候选黑名单条目，逐项单选 `keep` / `remove`（**默认全部 `keep`**）；点击提交前弹出确认清单列出即将移出的条目；弹窗关闭不改变批次 `pending` 状态 |
| `RecoveryResultPanel.vue` | `WorkbenchPage` | `batches: Array`（默认 `[]`） | 无 | **独立于处置表单渲染**（已处置、已归档状态仍可见）；展示批次状态（`in_progress` / `success` / `failed`）与逐项恢复结果（`recovered` / `not_required` / `failed`）及失败原因 |
| `AuditTimeline.vue` | `WorkbenchPage` | `items: Array`（`[]`）、`loading: Boolean`（`false`）、`total: Number`（`0`）、`page: Number`（`1`）、`pageSize: Number`（`20`） | `select-item`、`page-change` | 只读时间线，展示案件级操作轨迹；点击条目抛出 `select-item` 打开 `AuditDetailDialog` |
| `KpiCard.vue` | `DashboardPage` | `title: String`、`value: [String, Number]`、`tooltip: String`（`''`）、`clickable: Boolean`（`false`）、`loading: Boolean`（`false`） | `click` | 指标卡；`tooltip` 非空时在标题旁渲染 `el-tooltip` 说明图标；仅 `clickable=true` 时显示手型指针并抛出 `click` |

---

## 8. `layouts/MainLayout.vue`

* **结构**：顶栏 + 左侧导航栏 + 右侧内容区（`<router-view />`），外观引用 `ui.md §2`。
* **菜单 `v-if` 隐藏规则**：所有菜单项均通过 `usePermission.canSee(menuKey)` 控制显隐：
  * 态势大盘（`/dashboard`）：三角色可见；
  * 审核工作台（`/workbench`）：仅 `reviewer`；
  * 策略中心（`/strategy`）：仅 `strategist`；
  * 事件仿真（`/simulation`）：`reviewer`、`strategist`；
  * 审计中心（`/audit`）：仅 `admin`；
  * 系统配置（`/system`）：仅 `admin`。
* **侧栏折叠**：本地 `isCollapse` 状态，支持手动切换；进入 `/workbench` 且视口宽度在 `1280~1439px` 时自动折叠。
* **顶栏元素**：显示当前页面标题、用户 `display_name`、角色徽标与「退出登录」按钮（调用 `authStore.logout()`）。
* **调用的 api 函数**：间接调用 `api/auth.js`（`logout`）。
* **状态映射**：退出登录按钮自带 `loggingOut` 防抖态。

---

## 9. pages（9 个页面）

### 9.1 `DashboardPage.vue`（见 `ui.md §4.2`）

* **本地 state**：`timeRange`（`'today'` / `'7d'` / `'30d'`）、`overview`、`degradeData`、`degradeQuery`（`event_no`, `fault_type`, `fallback_action`, `page`, `page_size`）、`loading`、`error`。
* **computed**：`canClickPendingCases`（`isReviewer.value`）、`activeTab`（同步 `dashboardStore.activeTab`）。
* **生命周期**：`onMounted` 按当前 `activeTab` 拉取数据并初始化 `usePolling`（间隔与开关取自 `dashboardStore`）。
* **事件处理函数**：`handleTabChange`、`handleRangeChange`、`handleIntervalChange`、`handleManualRefresh`、`handlePendingCardClick`（仅 `reviewer` 跳 `/workbench`）、`handleDegradeSearch`、`handleDegradePageChange`。
* **调用的 api 函数**：API-17 `getOverview`、API-18 `getDegrade`。
* **关键交互要点**：
  * 两个标签页：「业务态势」「降级监控」；切换 `time_range` 立即重拉。
  * 5 个 `KpiCard`：事件请求量、实时拦截率、待审案件数（仅 `reviewer` 可点）、**自动拦截数**、预估挽回资损（含 `el-tooltip` 口径说明）。
  * 图表（趋势折线、风险类型环形、规则命中横向柱）均包在 `ChartCard` 中；最新事件滚屏以列表呈现。
  * 轮询失败保留上一次成功数据，不清空页面。

### 9.2 `WorkbenchPage.vue`（见 `ui.md §4.3`）

* **本地 state**：`filters`、`caseList`、`counts`、`pagination`、`activeCaseNo`、`caseDetail`、`selectedEventIndex`、`auditTrail`、`actionModal`（处置/释放/重开/改判/归档）、`showBlacklistModal`、`showGraphDialog`、`showSnapshotDialog`、`loadingList`、`loadingDetail`、`submitting`。
* **computed**：`activeEvent`（默认最新一条）、`ruleChanged`（仅重开复核且 activeEvent.version_diff_warning 为真）、`isLockedByOther`、`canClaim` / `canRelease` / `canDispose` / `canReopen` / `canReverse` / `canArchive`（按 `status` / `claimed_by` / `current_round` / `last_reopen_by` 计算）、`hasPendingConfirm`。
* **生命周期**：`onMounted` 拉取 `listCases`；若视口 `1280~1439px` 触发侧栏折叠。
* **事件处理函数**：`handleFilterSearch`、`handleSelectCase`（**只读不占锁**）、`handleSelectEventRow`、`handleClaim`（调 `claimCase`）、`handleRelease`、`handleDispose`、`handleReopen`、`handleReverse`、`handleSubmitBlacklistConfirm`、`handleArchive`、`handleOpenGraphModal`（打开后 `chart.resize()`）、`handleRestoreGraph`（`dispatchAction({ type: 'restore' })`）。
* **调用的 api 函数**：API-05 `listCases`、API-06 `getCaseDetail`、API-07 `listCaseAuditTrail`、API-08 `claimCase`、API-09 `releaseCase`、API-10 `disposeCase`、API-11 `reopenCase`、API-12 `reverseCase`、API-13 `confirmBlacklist`、API-14 `archiveCase`。
* **证据联动**：选中行改变时一并切换单据、特征、规则版本、阈值、差异标记及快照弹窗，兜底无证据时显示「未计算」和原因，清除上一笔证据。图谱不重复添加中心，按 truncated 展示截断提示。
* **关键交互要点**：
  * 左栏紧凑分页（`prev, pager, next` + 「共 N 个案件 · 第 X / Y 页」）。
  * 中栏事件表紧凑 4 列（事件编号、时间、风险分值、决策动作），表头显示「当前查看：EVT-xxx（第 N / M 条）」；`rule_snapshot` 常驻「查看当时规则快照」入口，仅重开复核且当前选中事件的版本或阈值变化时展示橙色警示。
  * 关系图谱使用 ECharts `graph`（`layout: 'none'` 固定放射坐标、上限 20 节点、截断提示、`roam: true`、节点点击看详情、放大弹窗 `85vw` / 画布 `70vh`）。
  * `RecoveryResultPanel` **独立于处置表单渲染**；存在 `pending_blacklist_confirm` 时常驻「处理黑名单确认」按钮可重新打开弹窗。
  * 右栏展示原评分/等级、原结论、最终结论、**最近重开人与最近重开原因**；已归档案件操作按钮均不可见；写操作一律回传 `round_no = caseDetail.current_round`；改判成功后自动弹出 `BlacklistConfirmModal`（默认全部保留）。

### 9.3 `StrategyPage.vue`（见 `ui.md §4.4`）

* **本地 state**：`activeTab`（`'rules'` / `'lists'`）、`ruleFilters`、`ruleList`、`thresholdForm`、`toggleModal`、`versionDrawer`、`listFilters`、`entryList`、`entryModal`、`removeModal`、`importModal`、`importErrors`、`conflictModal`、`loading`、`submitting`。
* **生命周期**：`onMounted` 并发拉取 `listRules` 与 `getThresholds`；切到名单 Tab 时拉取 `listEntries`。
* **事件处理函数**：`handleGoCreateRule`、`handleGoEditRule`、`handleToggleRule`（弹窗必填 `change_reason` 与 `verify_method`）、`handleOpenVersions`（只读）、`handleSaveThresholds`（含 `40006` 冲突弹窗处理）、`handleCreateEntry`、`handleUpdateEntry`、`handleRemoveEntry`（必填 `remove_reason` + 二次确认）、`handleImportFile`（失败展示 `data.errors` 行号与原因）、`handleDownloadTemplate`。
* **调用的 api 函数**：API-19 `listRules`、API-23 `toggleRule`、API-24 `listRuleVersions`、API-25 `getThresholds`、API-26 `updateThresholds`、API-27 `listEntries`、API-28 `createEntry`、API-29 `updateEntry`、API-30 `removeEntry`、API-31 `importEntries`、API-32 `downloadTemplate`。
* **关键交互要点**：规则集不提供删除、批量停用、回滚；名单 `expired` / `removed` 状态不可编辑、不可移出；`40006` 冲突弹窗展示当前编辑版本与最新生效版本，提供「保留当前内容」与「重新加载」。

### 9.4 `RuleEditPage.vue`（见 `ui.md §4.4`）

* **本地 state**：`isEdit`、`ruleId`、`form`（`rule_code`, `rule_name`, `event_type`, `conditions`, `score`, `change_reason`, `verify_method`, `version`）、`isDirty`、`conflictModal`、`loading`、`submitting`。
* **生命周期**：`onMounted` 若路由含 `ruleCode`，先调 `listRules({ keyword: ruleCode })` 取 `id`，再调 `getRule(id)` 回填表单；无 `ruleCode` 为新增。注册 `onBeforeRouteLeave` 未保存离开提醒。
* **事件处理函数**：`handleAstChange`、`handleSave`（新增调 `createRule` 保存后**立即启用**；编辑调 `updateRule` 必带 `version`）、`handleCancel`、`handleReloadConflict`。
* **调用的 api 函数**：API-19 `listRules`、API-20 `getRule`、API-21 `createRule`、API-22 `updateRule`。
* **关键交互要点**：集成 `RuleAstEditor`；`change_reason` 校验 5~200 字、`score` 1~100；提示「先保存再仿真」；保存成功后返回 `/strategy`。

### 9.5 `SimulationPage.vue`（见 `ui.md §4.5`）

* **本地 state**：`eventBasic`、`features`（14 项特征）、`sampleList`、`simulateFault`、`simResult`、`loading`、`running`。
* **computed**：从本次结果读取参与判定的生效规则数量与版本集合。
* **生命周期**：`onMounted` 仅拉取样本列表，审核员、策略师均不在此页请求规则管理接口。
* **事件处理函数**：`handleSelectSample`（填充 14 项特征）、`handleRunSimulation`、`handleReset`。输入改变即作废旧结果。
* **调用的 api 函数**：API-15 `runSimulation`、API-16 `listSamples`。
* **关键交互要点**：
  * 右栏 6 步链路：输入特征确认 → 名单匹配 → 命中规则明细 → 风险分值累加 → 风险等级判定 → 最终决策动作（标注「仅展示，不建案、不写流水、不计入大盘」）。
  * 展示后端返回的本次适用规则数量、版本、阈值。页面不发送自选规则或草稿。

### 9.6 `AuditPage.vue`（见 `ui.md §4.6`）

* **本地 state**：`filters`（`action_type`, `operator`, `object_id`, `start_time`, `end_time`）、`logs`、`pagination`、`selectedLog`、`showDetail`、`verifyResult`、`loading`、`verifying`。
* **生命周期**：`onMounted` 调 `listAuditLogs`。
* **事件处理函数**：`handleSearch`、`handlePageChange`、`handleOpenDetail`（调 `getAuditLog`）、`handleVerifyChain`（调 `verifyChain` 展示 `valid` / `checked_count` / `broken_audit_id` / `reason`）。
* **调用的 api 函数**：API-33 `listAuditLogs`、API-34 `getAuditLog`、API-35 `verifyChain`。
* **关键交互要点**：全页只读，无任何新增、编辑、删除入口。

### 9.7 `SystemPage.vue`（见 `ui.md §4.7`）

* **本地 state**：`accounts`、`pagination`、`params`、`loading`。
* **生命周期**：`onMounted` 并发调 `listAccounts` 与 `getSystemParams`。
* **事件处理函数**：`handlePageChange`。
* **调用的 api 函数**：API-36 `listAccounts`、API-37 `getSystemParams`。
* **关键交互要点**：预置账号分页列表 + 7 张只读运行参数卡（`response_time_budget_ms`、`feature_windows`、`merge_window_minutes`、`grey_default_days`、`graph_node_limit`、`audit_retention_days`、`fallback_policy`），全页无启停按钮。

### 9.8 `LoginPage.vue`（见 `ui.md §4.1`）

* **本地 state**：`form`（`username`, `password`）、`submitting`、`errorMsg`。
* **事件处理函数**：`handleSubmit`（调用 `authStore.login`，错误文案直接展示后端 `message`，如 `30104` 账号或密码错、`30103` 账号已停用）。
* **调用的 api 函数**：经 `authStore.login` 调用 API-01 `login`。

### 9.9 `ForbiddenPage.vue`

* **本地 state**：无。
* **事件处理函数**：`handleGoHome`（按 `getDefaultPathByRole(authStore.role)` 跳转）。
* **调用的 api 函数**：无。
* **渲染**：`el-result` 无权限提示 + 「返回首页」按钮。

---

## 10. `mock/` 与联调约定

* `frontend/src/mock/` 仅在前端独立开发期使用，按 `api-contract V1.2` 的响应 `data` 结构提供静态样本。
* 切换真实后端联调时，通过 Vite 开发代理将 `/api` 转发至后端服务地址，无需修改 `api/client.js` 与任何业务页面代码。

---

## 11. 页面状态 ↔ 接口映射总表

| 页面 | 调用的 api 函数 | `loading` 触发 | `empty` 触发 | `error` 触发 | `403` 触发 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `LoginPage` | API-01 | 登录提交期间 | 不适用 | 后端返回 `30104` / `30103` / 网络异常 | 不适用 |
| `DashboardPage` | API-17、API-18 | 切换范围或首次拉取 | 列表/趋势返回空 | 接口失败（轮询失败保留旧数据） | 守卫跳转 `/403` |
| `WorkbenchPage` | API-05 \~ API-14 | 列表/详情拉取或动作提交 | `caseList.length === 0` 或未选中案件 | 列表/详情/操作返回非 0 | 非 `reviewer` 跳 `/403` |
| `StrategyPage` | API-19、23 \~ 32 | 列表/弹窗提交 | 规则或名单返回空 | 接口失败（`40006` 走冲突弹窗） | 非 `strategist` 跳 `/403` |
| `RuleEditPage` | API-19 \~ 22 | 编辑回填或保存提交 | 不适用 | 拉取或保存失败（`40006` 走冲突弹窗） | 非 `strategist` 跳 `/403` |
| `SimulationPage` | API-15、16 | 拉取样本或执行仿真 | 未执行仿真或样本为空 | 执行失败 | 仅 `reviewer`/`strategist` 可进 |
| `AuditPage` | API-33 \~ 35 | 查询/校验哈希链 | `logs.length === 0` | 接口失败 | 非 `admin` 跳 `/403` |
| `SystemPage` | API-36、37 | 首次拉取或翻页 | `accounts.length === 0` | 接口失败 | 非 `admin` 跳 `/403` |
| `ForbiddenPage` | 无 | 无 | 无 | 无 | 本页即 `403` 目标页 |

---

## 12. 自检表与偏差 / 缺口记录

### 12.1 自检表

| 序号 | 自检项 | 状态 |
| :---: | :--- | :---: |
| 1 | 36 个接口全部在 `api/*.js` 封装且每个函数标注 API 编号；API-04 明确不封装并说明原因 | ☑ |
| 2 | `client.js` 六条要点齐全（baseURL、token 注入、信封解包与错误提示、401/403 跳转、`X-Request-Id`、blob 下载与 multipart 上传） | ☑ |
| 3 | 路由表 10 条、`meta.roles` 与 `ui.md §3` 逐行一致；守卫三条规则与默认落点齐全 | ☑ |
| 4 | 8 个公共组件 + 5 个页面私有组件逐个有 props / emits / 内部行为 | ☑ |
| 5 | 9 个页面逐个有 state / computed / 生命周期 / 事件处理函数 / 调用的 api 函数 / 四态 | ☑ |
| 6 | `usePolling` 五条行为（防重叠、可见性暂停、卸载清理、间隔变更重启、失败保留旧数据）齐全 | ☑ |
| 7 | 工作台关键交互（点开只读不占锁、开始审核才占锁、`round_no` 必带、事件行选中联动、`rule_snapshot` 常驻入口、恢复面板独立渲染、待确认批次可重开）全部写到 | ☑ |
| 8 | 规则编辑页两层 AST 限制与「新建保存即启用、未保存离开提醒、先保存再仿真」全部写到 | ☑ |
| 9 | 两个仿真角色只调用 API-15/16，按事件类型只读生效规则 | ☑ |
| 10 | 仅使用白名单依赖，无禁用技术或旧业务口径词 | ☑ |
| 11 | 末尾附偏差 / 缺口记录表 | ☑ |

### 12.2 与上游文档的偏差 / 缺口 / 自行定稿项

| 序号 | 项 | 说明与处理方式 |
| :---: | :--- | :--- |
| 1 | 页面文件名差异 | `module-design §3.3` 使用 `CaseWorkbenchPage.vue` 等命名，本文件严格按 `ui.md §3` 定稿为 `WorkbenchPage.vue` / `StrategyPage.vue` / `SimulationPage.vue` / `AuditPage.vue` / `SystemPage.vue`；建议后续将 `module-design §3.3` 同步为 `ui.md §3` 命名 |
| 2 | API-04 不在前端封装 | `POST /api/events/ingest` 按契约由造数脚本调用，不向前端页面暴露，故前端 `api/` 仅封装其余 36 个接口 |