-- ============================================================================
-- 文件名称：sql/schema.sql
-- 项目名称：电商风险控制系统（模块设计阶段交付 DDL）
-- 文件用途：全库 20 张业务、策略、决策、审核与审计表的唯一 DDL 源
-- 适用版本：MySQL 8.0+（存储引擎 InnoDB，字符集 utf8mb4，排序规则 utf8mb4_0900_ai_ci）
-- 执行说明：本文件支持重复执行。执行顺序为：
--           1. SET NAMES utf8mb4 与会话时区 UTC（+00:00）；
--           2. 按与外键依赖无关的顺序 DROP TABLE IF EXISTS 清理全部 20 张表；
--           3. 依次 CREATE TABLE 重建全部 20 张表与全部索引。
-- 严重警示：执行本脚本会删除并重建演示库中的全部 20 张表，清空全部既有数据！
--           禁止在需要保留正式审计记录的数据库上执行本脚本。
--           结构调整请直接修改本文件，在确认目标为演示库并完成备份后重跑 init_db.py。
-- 设计约束：
--   1. 不建物理外键：表间关联关系由普通索引与应用层显式事务保证，规避外键锁竞争并
--      支持清晰控制加锁顺序与可重复重建表结构；总纲 §6.1 的全部关联键均已建立索引。
--   2. 禁用数据库特性：不使用存储过程、触发器、视图、分区表、FULLTEXT、生成列、
--      函数索引、不可见索引、CHECK 约束；全部业务约束与字段合法性均在应用层校验。
--   3. 类型与精度统一：主键统一 BIGINT UNSIGNED AUTO_INCREMENT；时间统一 DATETIME(3)
--      存储 UTC（接口层按北京时间 YYYY-MM-DD HH:mm:ss 互转）；金额统一 DECIMAL(12,2)；
--      布尔统一 TINYINT(1)；状态与枚举统一 VARCHAR(32)；结构化快照统一 JSON。
--   4. user_id 二义性说明：risk_event.user_id 属于买家域（关联 buyers.id）；
--      rule_version.user_id、case_actions.user_id、audit_log.user_id 等操作类字段
--      属于内部人员域（关联 users.id），两域物理隔离，禁止跨表以同值推断为同一主体。
--   5. 命名与大小写约定：库表、字段一律 snake_case；唯一索引以 uk_ 开头，普通索引以
--      idx_ 开头；buyers.buyer_no 与 devices.device_no 仅允许大写字母、数字与连字符，
--      防止 utf8mb4_0900_ai_ci 大小写不敏感导致误合并。
-- ============================================================================

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- ----------------------------------------------------------------------------
-- 清理既有表（共 20 张，无物理外键依赖，按从子到父顺序清理）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS audit_head;
DROP TABLE IF EXISTS recovery_items;
DROP TABLE IF EXISTS recovery_batches;
DROP TABLE IF EXISTS case_actions;
DROP TABLE IF EXISTS event_hits;
DROP TABLE IF EXISTS risk_event;
DROP TABLE IF EXISTS risk_case;
DROP TABLE IF EXISTS rule_version;
DROP TABLE IF EXISTS risk_rule;
DROP TABLE IF EXISTS threshold_config;
DROP TABLE IF EXISTS list_entry;
DROP TABLE IF EXISTS after_sales;
DROP TABLE IF EXISTS coupon_records;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS login_history;
DROP TABLE IF EXISTS buyers;
DROP TABLE IF EXISTS devices;
DROP TABLE IF EXISTS ip_geo_dict;
DROP TABLE IF EXISTS users;

-- ============================================================================
-- 1. 内部身份与审计域（users、audit_log、audit_head）
-- ============================================================================

-- 表职责：内部风控后台登录账号表，保存审核员、策略师与管理员的身份、角色及令牌版本
CREATE TABLE users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '内部账号主键 ID',
  username VARCHAR(64) NOT NULL COMMENT '登录用户名（全局唯一，大小写不敏感）',
  display_name VARCHAR(64) NOT NULL COMMENT '显示姓名（如张审核、李复核）',
  password_hash VARCHAR(255) NOT NULL COMMENT 'bcrypt 密码哈希（严禁明文存储或返回）',
  role VARCHAR(32) NOT NULL COMMENT '角色枚举：reviewer/strategist/admin',
  status VARCHAR(32) NOT NULL DEFAULT 'active' COMMENT '账号状态：active(启用)/disabled(停用)',
  token_version INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '令牌版本号，登出/改角色/停用时递增以失效旧令牌',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_username (username) COMMENT '登录与每次受保护请求按用户名唯一校验状态和令牌版本'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='内部风控后台账号表';

-- ============================================================================
-- 2. 模拟电商主体与情报域（devices、buyers、login_history、ip_geo_dict）
-- ============================================================================

-- 表职责：终端设备档案表，记录设备编号、指纹及首次/最近出现时间，支撑聚集与图谱查询
CREATE TABLE devices (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '设备主键 ID',
  device_no VARCHAR(64) NOT NULL COMMENT '设备编号/指纹标识（全局唯一，仅允许大写字母、数字、连字符，如 DEV-8A3F91C）',
  fingerprint VARCHAR(128) NULL COMMENT '终端环境指纹摘要（辅助展示）',
  first_seen_at DATETIME(3) NOT NULL COMMENT '首次出现时间（UTC）',
  last_seen_at DATETIME(3) NOT NULL COMMENT '最近出现时间（UTC，接入事件晚于当前值时更新）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_device_no (device_no) COMMENT '按设备编号唯一解析与 T1 并发补建去重'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟电商设备档案表';

-- 表职责：模拟电商买家表，保存买家注册事实（注册时间、注册 IP、注册设备），作为账号年龄与注册聚集特征来源
CREATE TABLE buyers (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '买家主键 ID',
  buyer_no VARCHAR(32) NOT NULL COMMENT '买家业务编号（全局唯一，仅允许大写字母、数字、连字符，如 U20261201001）',
  account_name VARCHAR(64) NOT NULL COMMENT '买家账号名称',
  phone VARCHAR(20) NOT NULL COMMENT '绑定手机号（11 位数字，列表默认脱敏中间 4 位）',
  reg_time DATETIME(3) NOT NULL COMMENT '账号注册时间（UTC，用于 user_reg_age_hours 特征）',
  reg_ip VARCHAR(45) NOT NULL COMMENT '注册来源 IPv4/IPv6 地址',
  device_id BIGINT UNSIGNED NOT NULL COMMENT '注册设备 ID（关联 devices.id）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_buyer_no (buyer_no) COMMENT '事件接入按买家业务编号唯一解析买家主键',
  KEY idx_device_reg_time (device_id, reg_time) COMMENT 'B·总纲§6.2：同注册设备近 24 小时去重注册买家数聚合',
  KEY idx_reg_ip_reg_time (reg_ip, reg_time) COMMENT 'B·总纲§6.2：同注册 IP 近 24 小时去重注册买家数聚合'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟电商买家注册档案表';

-- 表职责：买家成功登录历史表，记录历次允许登录的事实，支撑异地登录城市比对特征
CREATE TABLE login_history (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '登录历史主键 ID',
  buyer_id BIGINT UNSIGNED NOT NULL COMMENT '买家 ID（关联 buyers.id）',
  login_time DATETIME(3) NOT NULL COMMENT '成功登录时间（UTC，取事件 event_time）',
  ip VARCHAR(45) NOT NULL COMMENT '成功登录来源 IP',
  device_id BIGINT UNSIGNED NOT NULL COMMENT '登录设备 ID（关联 devices.id）',
  source_event_id BIGINT UNSIGNED NULL COMMENT '来源风险事件 ID（关联 risk_event.id；预置历史登录为 NULL，实时/人工/改判放行时填入防重）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '记录写入时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_source_event (source_event_id) COMMENT '保证同一 login 事件首次变为允许登录时仅追加一条历史',
  KEY idx_buyer_login_time (buyer_id, login_time, id) COMMENT 'L·总纲§6.2：定位该买家最近一次成功登录记录',
  KEY idx_device_id (device_id) COMMENT '总纲§6.1 关联键索引，辅助按设备排查登录事实'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟买家成功登录历史表';

-- 表职责：本地只读 IP 情报字典表，按 IPv4 整数范围与前缀长度映射省市和网络类别（seed 写入，运行期只读）
CREATE TABLE ip_geo_dict (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '网段记录主键 ID',
  ip_start INT UNSIGNED NOT NULL COMMENT '起始 IPv4 无符号整数',
  ip_end INT UNSIGNED NOT NULL COMMENT '结束 IPv4 无符号整数',
  prefix_len TINYINT UNSIGNED NOT NULL COMMENT 'CIDR 前缀长度（0~32，最长前缀优先匹配）',
  cidr VARCHAR(32) NOT NULL COMMENT 'CIDR 网段展示文本（如 114.242.0.0/16）',
  province VARCHAR(64) NOT NULL COMMENT '所属省份（未知网段填「未知」）',
  city VARCHAR(64) NOT NULL COMMENT '所属城市（未知网段填「未知」）',
  ip_type VARCHAR(32) NOT NULL COMMENT '网络类型：residential/mobile/idc/proxy/unknown',
  remark VARCHAR(255) NULL COMMENT '网段用途备注',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '初始化时间（UTC）',
  PRIMARY KEY (id),
  KEY idx_ip_range (ip_start, ip_end) COMMENT 'G·总纲§6.2：IPv4 范围候选查询，配合 ORDER BY prefix_len DESC, id ASC LIMIT 1'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='本地静态 IP 归属地与网络类别字典表';

-- ============================================================================
-- 3. 模拟电商业务单据域（orders、coupon_records、after_sales）
-- ============================================================================

-- 表职责：模拟电商订单表，下单与支付事件共享同一订单记录，支撑待支付订单统计与风控状态联动恢复
CREATE TABLE orders (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '订单主键 ID',
  order_no VARCHAR(40) NOT NULL COMMENT '订单业务编号（全局唯一，如 ORD202612210001）',
  buyer_id BIGINT UNSIGNED NOT NULL COMMENT '所属买家 ID（关联 buyers.id）',
  device_id BIGINT UNSIGNED NOT NULL COMMENT '下单设备 ID（关联 devices.id）',
  ip VARCHAR(45) NOT NULL COMMENT '下单来源 IP',
  product_name VARCHAR(128) NOT NULL COMMENT '商品名称',
  category VARCHAR(64) NOT NULL COMMENT '商品品类',
  amount DECIMAL(12,2) NOT NULL COMMENT '订单应付标的总额（元，必须大于 0）',
  pay_status VARCHAR(32) NOT NULL DEFAULT 'unpaid' COMMENT '支付状态：unpaid/paid/refunded',
  status VARCHAR(32) NOT NULL DEFAULT 'created' COMMENT '业务状态：created/suspended/paid_shipping/completed/cancelled_by_risk/cancelled_by_user/closed_timeout',
  pre_risk_status VARCHAR(32) NULL COMMENT '风控挂起或取消前的原始业务状态（仅首次从 created 切入风控态时记录，供恢复使用）',
  shipping_address VARCHAR(255) NOT NULL COMMENT '收货地址（省市区及门牌）',
  shipping_phone VARCHAR(20) NOT NULL COMMENT '收货手机号（11 位数字）',
  ordered_at DATETIME(3) NOT NULL COMMENT '下单业务时间（UTC，取 order_create 事件 event_time）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '记录创建时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '记录更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_order_no (order_no) COMMENT '订单编号唯一校验，支付/售后/恢复按单号定位',
  KEY idx_buyer_status_created (buyer_id, status, created_at) COMMENT 'O·总纲§6.2：同买家近 24 小时待支付订单数聚合',
  KEY idx_buyer_ordered_at (buyer_id, ordered_at) COMMENT '按买家检索历史订单',
  KEY idx_device_id (device_id) COMMENT '总纲§6.1 关联键索引',
  KEY idx_shipping_phone (shipping_phone) COMMENT '一跳关联图谱按收货手机号检索',
  KEY idx_shipping_address (shipping_address) COMMENT '一跳关联图谱按收货地址检索'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟电商订单表';

-- 表职责：模拟领券记录表，记录优惠券领取实例、面额、有效期与风控挂起/作废/恢复状态
CREATE TABLE coupon_records (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '领券记录主键 ID',
  coupon_record_no VARCHAR(40) NOT NULL COMMENT '领券记录业务编号（全局唯一，如 CPN202612210088）',
  buyer_id BIGINT UNSIGNED NOT NULL COMMENT '领券买家 ID（关联 buyers.id）',
  device_id BIGINT UNSIGNED NOT NULL COMMENT '领券设备 ID（关联 devices.id）',
  ip VARCHAR(45) NOT NULL COMMENT '领券来源 IP',
  coupon_code VARCHAR(40) NOT NULL COMMENT '优惠券批次编码',
  coupon_name VARCHAR(128) NOT NULL COMMENT '优惠券名称',
  face_value DECIMAL(12,2) NOT NULL COMMENT '优惠券面额（元，必须大于 0）',
  claimed_at DATETIME(3) NOT NULL COMMENT '领券业务时间（UTC，取 coupon_receive 事件 event_time）',
  expire_at DATETIME(3) NOT NULL COMMENT '优惠券有效期截止时间（UTC，恢复时用于判断是否已过期）',
  status VARCHAR(32) NOT NULL DEFAULT 'valid' COMMENT '业务状态：valid/suspended/invalid_by_risk/used/expired',
  pre_risk_status VARCHAR(32) NULL COMMENT '风控挂起或作废前的原始业务状态',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '记录创建时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '记录更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_coupon_record_no (coupon_record_no) COMMENT '领券记录编号唯一校验与恢复按单号定位',
  KEY idx_buyer_claimed_at (buyer_id, claimed_at) COMMENT '总纲§6.1 关联键索引，按买家查询领券记录',
  KEY idx_device_id (device_id) COMMENT '总纲§6.1 关联键索引'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟电商领券记录表';

-- 表职责：模拟售后退款申请表，关联原订单并记录退款金额、原因、收货维度与风控驳回/恢复状态
CREATE TABLE after_sales (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '售后申请主键 ID',
  after_sale_no VARCHAR(40) NOT NULL COMMENT '售后申请业务编号（全局唯一，如 AFS202612210012）',
  order_id BIGINT UNSIGNED NOT NULL COMMENT '关联原订单 ID（关联 orders.id）',
  buyer_id BIGINT UNSIGNED NOT NULL COMMENT '申请退款买家 ID（关联 buyers.id）',
  device_id BIGINT UNSIGNED NOT NULL COMMENT '申请设备 ID（关联 devices.id）',
  ip VARCHAR(45) NOT NULL COMMENT '申请来源 IP',
  refund_amount DECIMAL(12,2) NOT NULL COMMENT '申请退款金额（元，必须大于 0）',
  refund_reason VARCHAR(32) NOT NULL COMMENT '退款原因：not_received/damaged/quality_issue/other',
  shipping_address VARCHAR(255) NOT NULL COMMENT '收货地址（用于同地址退款聚集统计）',
  shipping_phone VARCHAR(20) NOT NULL COMMENT '收货手机号（11 位数字，用于手机号退款率统计）',
  status VARCHAR(32) NOT NULL DEFAULT 'pending_process' COMMENT '业务状态：pending_process/suspended/rejected_by_risk/refund_completed/withdrawn_by_user',
  pre_risk_status VARCHAR(32) NULL COMMENT '风控挂起或驳回前的原始业务状态',
  applied_at DATETIME(3) NOT NULL COMMENT '申请时间（UTC，取 after_sale_apply 事件 event_time）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '记录创建时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '记录更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_after_sale_no (after_sale_no) COMMENT '售后编号唯一校验与恢复按单号定位',
  KEY idx_order_id (order_id) COMMENT '总纲§6.1 关联键索引，按订单查询售后申请',
  KEY idx_buyer_applied_at (buyer_id, applied_at) COMMENT '按买家检索历史售后记录',
  KEY idx_shipping_phone (shipping_phone) COMMENT '一跳关联图谱按收货手机号检索',
  KEY idx_shipping_address (shipping_address) COMMENT '一跳关联图谱按收货地址检索'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟电商售后退款申请表';

-- ============================================================================
-- 4. 策略配置与名单域（risk_rule、rule_version、threshold_config、list_entry）
-- ============================================================================

-- 表职责：风控规则当前态表，保存受限两层 JSON AST 条件、分值、启停状态及乐观锁版本号
CREATE TABLE risk_rule (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '规则主键 ID',
  rule_code VARCHAR(32) NOT NULL COMMENT '规则唯一编码（如 R-CPN-001）',
  rule_name VARCHAR(128) NOT NULL COMMENT '规则名称（不超过 40 字）',
  event_type VARCHAR(32) NOT NULL DEFAULT 'all' COMMENT '适用事件：all/login/coupon_receive/order_create/order_pay/after_sale_apply',
  conditions_json JSON NOT NULL COMMENT '两层受限条件 AST JSON（组间 OR、组内 AND，1~2 组、每组 1~5 条、合计不超过 10 条）',
  score TINYINT UNSIGNED NOT NULL COMMENT '命中后累加单项分值（1~100 整数）',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '启用状态：1(启用)/0(停用)，新建保存即启用',
  version INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '当前版本号（从 1 起，每次保存递增，用于编辑乐观锁校验）',
  created_by BIGINT UNSIGNED NOT NULL COMMENT '创建人内部账号 ID（关联 users.id）',
  updated_by BIGINT UNSIGNED NOT NULL COMMENT '最近修改人内部账号 ID（关联 users.id）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_rule_code (rule_code) COMMENT '规则编码唯一检索与编辑页定位',
  KEY idx_enabled_score_id (enabled, score, id) COMMENT '总纲§6.2：读取启用规则集并按 score DESC, id ASC 稳定求值'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='风控规则当前态表';

-- 表职责：风控规则只读版本快照表，留存历次新增/编辑/启停的完整内容、原因与验证方式（保留 1095 天）
CREATE TABLE rule_version (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '规则版本主键 ID',
  rule_id BIGINT UNSIGNED NOT NULL COMMENT '所属规则 ID（关联 risk_rule.id）',
  rule_code VARCHAR(32) NOT NULL COMMENT '本版本规则编码快照',
  rule_name VARCHAR(128) NOT NULL COMMENT '本版本规则名称快照',
  event_type VARCHAR(32) NOT NULL COMMENT '本版本适用事件类型快照',
  version INT UNSIGNED NOT NULL COMMENT '版本号（与 risk_rule.version 对应）',
  change_type VARCHAR(32) NOT NULL COMMENT '变更类型：create/edit/toggle',
  conditions_json JSON NOT NULL COMMENT '本版本条件 AST JSON 快照',
  score TINYINT UNSIGNED NOT NULL COMMENT '本版本分值快照（1~100）',
  enabled TINYINT(1) NOT NULL COMMENT '本版本启停状态快照（1/0）',
  change_reason VARCHAR(255) NOT NULL COMMENT '变更原因（必填，5~200 字）',
  verify_method VARCHAR(32) NOT NULL COMMENT '验证方式：simulation/replay/experience',
  user_id BIGINT UNSIGNED NOT NULL COMMENT '操作人内部账号 ID（关联 users.id）',
  username_snapshot VARCHAR(64) NOT NULL COMMENT '操作人用户名快照',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '版本快照生成时间（UTC，保留 1095 自然日）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_rule_version (rule_id, version) COMMENT '总纲§6.2：单规则版本号唯一与按版本回查快照',
  KEY idx_rule_created (rule_id, created_at, id) COMMENT '规则编辑页右侧变更留痕时间线倒序查询',
  KEY idx_user_id (user_id) COMMENT '总纲§6.1 关联键索引'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='风控规则只读版本快照表';

-- 表职责：全局判定阈值配置表（单行 id=1），与规则表分离管理并记录人审案件量基线
CREATE TABLE threshold_config (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '配置主键 ID（固定单行 id=1）',
  review_threshold TINYINT UNSIGNED NOT NULL COMMENT '人审阈值（默认 60，满足 0 < review < reject < 100）',
  reject_threshold TINYINT UNSIGNED NOT NULL COMMENT '拦截阈值（默认 80，满足 0 < review < reject < 100）',
  version INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '阈值配置版本号（每次调整递增）',
  change_reason VARCHAR(255) NOT NULL COMMENT '最近一次调整原因',
  verify_method VARCHAR(32) NOT NULL COMMENT '验证方式：simulation/replay/experience',
  pending_case_baseline INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '变更保存瞬间「待审 + 审核中」案件总数基线',
  updated_by BIGINT UNSIGNED NOT NULL COMMENT '最近操作人内部账号 ID（关联 users.id）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '最近更新时间（UTC）',
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全局人审与拦截阈值配置表';

-- 表职责：多维黑白灰名单表，物理 status 仅存 active/removed，expired 由读时按 expire_at 派生；支持失效/移出同键重激活
CREATE TABLE list_entry (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '名单主键 ID',
  list_type VARCHAR(32) NOT NULL COMMENT '名单类型：black(黑)/white(白)/grey(灰)',
  dimension VARCHAR(32) NOT NULL COMMENT '主体维度：user/phone/ip/device/address',
  value VARCHAR(255) NOT NULL COMMENT '主体取值（按维度校验格式）',
  reason VARCHAR(255) NOT NULL COMMENT '加入或重激活原因（2~200 字）',
  expire_at DATETIME(3) NULL COMMENT '到期时间（UTC；NULL 为永久有效，灰名单默认北京时间录入日 +30 日的日末，含最后一秒）',
  status VARCHAR(32) NOT NULL DEFAULT 'active' COMMENT '物理状态：仅存 active/removed；expired 读取时按 expire_at <= 当前 UTC 派生',
  created_by BIGINT UNSIGNED NOT NULL COMMENT '加入或最近重激活操作人内部账号 ID（关联 users.id）',
  removed_by BIGINT UNSIGNED NULL COMMENT '逻辑移出操作人内部账号 ID（关联 users.id）',
  removed_at DATETIME(3) NULL COMMENT '逻辑移出时间（UTC）',
  remove_reason VARCHAR(255) NULL COMMENT '逻辑移出原因',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '首次录入或最近重激活时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '最近更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_dim_val_type (dimension, value, list_type) COMMENT '总纲§6.2：主体查色、并发去重与失效/移出同键重激活原行定位',
  KEY idx_type_status_expire (list_type, status, expire_at) COMMENT '实时判定生效名单过滤与名单库状态筛选',
  KEY idx_created_at_id (created_at, id) COMMENT '名单库列表默认时间倒序分页'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='多维黑白灰名单表';

-- ============================================================================
-- 5. 决策事件、命中与审核处置域（risk_case、risk_event、event_hits、case_actions、recovery_*）
-- ============================================================================

-- 表职责：风险案件表，承载待审/审核中/已处置/已归档四态流转、审核轮次、认领锁与原结论只读留存
CREATE TABLE risk_case (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '案件主键 ID',
  case_no VARCHAR(32) NOT NULL COMMENT '案件业务编号（全局唯一，如 CASE202612210001）',
  buyer_id BIGINT UNSIGNED NOT NULL COMMENT '涉事买家 ID（关联 buyers.id）',
  event_type VARCHAR(32) NOT NULL COMMENT '归属单一事件类型：login/coupon_receive/order_create/order_pay/after_sale_apply',
  source VARCHAR(32) NOT NULL COMMENT '案件来源：system_auto_reject/system_review（创建时固定，永不修改）',
  status VARCHAR(32) NOT NULL COMMENT '案件四态：pending_review/reviewing/resolved/archived',
  current_round INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '当前审核轮次（新建为 1，仅重开复核 +1）',
  risk_level VARCHAR(32) NOT NULL COMMENT '案件风险等级：low/medium/high（合并事件取最高）',
  risk_score TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '最新关联事件风险评分（0~100；兜底转人审记 0）',
  event_count INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '案下关联事件总数（reject 案恒为 1）',
  first_event_time DATETIME(3) NOT NULL COMMENT '首条事件发生时间（UTC，合并窗口左闭右开起点，固定不滑动）',
  last_event_time DATETIME(3) NOT NULL COMMENT '最新事件发生时间（UTC）',
  claimed_by BIGINT UNSIGNED NULL COMMENT '当前认领审核员内部账号 ID（关联 users.id）',
  claimed_at DATETIME(3) NULL COMMENT '最近认领时间（UTC）',
  original_conclusion VARCHAR(32) NULL COMMENT '原审核结论（首次形成后永久只读：auto_reject/manual_pass/manual_reject/manual_reject_blacklist）',
  final_conclusion VARCHAR(32) NULL COMMENT '当前最终结论（枚举同 original_conclusion，改判放行后更新为 manual_pass）',
  closed_at DATETIME(3) NULL COMMENT '最近一次进入 resolved 状态的完成时间（UTC）',
  last_reopen_by BIGINT UNSIGNED NULL COMMENT '最近一次重开人内部账号 ID（关联 users.id）',
  last_reopen_reason VARCHAR(255) NULL COMMENT '最近一次重开必填原因',
  last_reopened_at DATETIME(3) NULL COMMENT '最近一次重开时间（UTC）',
  archived_at DATETIME(3) NULL COMMENT '手动归档时间（UTC）',
  archived_by BIGINT UNSIGNED NULL COMMENT '归档操作人内部账号 ID（关联 users.id）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '建案时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_case_no (case_no) COMMENT '按案件业务编号唯一检索',
  KEY idx_case_merge (buyer_id, event_type, source, status, first_event_time) COMMENT '总纲§6.2：review 1 小时左闭右开窗口合并候选锁定',
  KEY idx_case_status_created (status, created_at, id) COMMENT '总纲§6.2：审核工作台队列状态筛选与倒序分页',
  KEY idx_claimed_status (claimed_by, status) COMMENT '审核工作台「我审核中」快捷视图筛选',
  KEY idx_last_event_time (last_event_time, id) COMMENT '审核工作台按触发时间筛选与排序'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='风险案件与协作锁定表';

-- 表职责：风险事件流水与判定证据表；列分为 T1 原始输入、T2/T3 固化证据、人工流转可变列三区，特征聚合不按 decision 过滤
CREATE TABLE risk_event (
  -- [区 1：原始接入与主体维度列 —— T1 提交后原文冻结，禁止修改]
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '事件主键 ID',
  event_no VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin NOT NULL COMMENT '调用方传入的唯一事件编号（长度 <=32，如 EVT20261221000101）',
  request_hash CHAR(64) NOT NULL COMMENT '规范化业务请求字段 SHA-256 十六进制摘要（不含 simulate_fault，用于幂等比对）',
  event_type VARCHAR(32) NOT NULL COMMENT '事件类型：login/coupon_receive/order_create/order_pay/after_sale_apply',
  user_id BIGINT UNSIGNED NOT NULL COMMENT '买家域 ID（关联 buyers.id，非内部账号 users.id）',
  event_time DATETIME(3) NOT NULL COMMENT '业务事件发生时间（UTC，窗口统计基准）',
  device_id BIGINT UNSIGNED NOT NULL COMMENT '操作设备 ID（关联 devices.id）',
  ip VARCHAR(45) NOT NULL COMMENT '操作来源 IP',
  phone VARCHAR(20) NULL COMMENT '收货手机号（11 位数字，下单与售后事件必填）',
  address VARCHAR(255) NULL COMMENT '收货地址（下单与售后事件必填）',
  biz_no VARCHAR(40) NULL COMMENT '关联业务单据编号（领券/订单/售后编号，login 为 NULL）',
  subject_amount DECIMAL(12,2) NOT NULL DEFAULT 0.00 COMMENT '标的面额（元：登录 0.00、领券取面额、交易取订单/支付/退款额）',
  raw_request_json JSON NOT NULL COMMENT '原始事件业务请求 JSON（不含 simulate_fault）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT 'T1 接入落库时间（UTC）',
  -- [区 2：判定固化证据列 —— 仅 T2 或 T3 首次回填一次，之后永久只读，绝不重算覆盖]
  decision VARCHAR(32) NULL COMMENT '首次判定决策动作：pass/review/reject（NULL 表示判定中或崩溃遗留，大盘按 IS NOT NULL 过滤）',
  risk_score TINYINT UNSIGNED NULL COMMENT '封顶后最终风险评分（0~100；兜底异常为 NULL）',
  rule_score_raw SMALLINT UNSIGNED NULL COMMENT '封顶前原始累加分（灰名单加分与命中规则分值之和；名单短路为 0，兜底为 NULL）',
  risk_level VARCHAR(32) NULL COMMENT '首次判定风险等级：low/medium/high',
  feature_snapshot JSON NULL COMMENT '判定瞬间 14 项特征快照 JSON（兜底未完成时记 NULL）',
  list_basis JSON NULL COMMENT '名单命中依据 JSON（含短路说明与灰名单 +30 标记）',
  hit_detail JSON NULL COMMENT '规则逐条求值与命中组/条件实值明细 JSON',
  rule_version_ids JSON NULL COMMENT '判定时刻生效的 rule_version.id 集合 JSON',
  case_created TINYINT(1) NULL COMMENT '首次判定是否新建案件，T1 为空，T2/T3 固化，合并和放行为 0',
  thresholds JSON NULL COMMENT '判定时刻生效阈值快照 JSON（如 {"review":60,"reject":80}）',
  degraded TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否触发 Fail-Open 降级放行（1 是/0 否，Fail-Closed 记 0）',
  fault_type VARCHAR(32) NULL COMMENT '兜底故障类型：timeout/exception（正常判定为 NULL）',
  judge_ms INT UNSIGNED NULL COMMENT 'T2 判定阶段耗时（毫秒，不含 T3 兜底耗时）',
  fallback_ms INT UNSIGNED NULL COMMENT 'T3 兜底处理耗时（毫秒，正常判定为 NULL）',
  judged_at DATETIME(3) NULL COMMENT '首次判定或兜底回填完成时间（UTC）',
  -- [区 3：可变业务列 —— 随建案、人工处置与改判恢复更新，不影响区 2 固化证据]
  case_id BIGINT UNSIGNED NULL COMMENT '归属案件 ID（关联 risk_case.id；pass 或降级放行为 NULL）',
  current_decision VARCHAR(32) NULL COMMENT '当前有效结论：pass/review/reject（T1 为 NULL，T2/T3 回填初值同 decision，处置/改判时更新；资损估值读该列）',
  biz_status VARCHAR(32) NOT NULL DEFAULT 'normal' COMMENT '事件级业务处置态：normal/suspended/blocked/released',
  biz_updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '事件级业务处置态最近更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_event_no (event_no) COMMENT '事件号全局唯一约束与接入幂等防重兜底',
  KEY idx_user_type_time (user_id, event_type, event_time) COMMENT 'U·总纲§6.2：买家领券/支付/高额退款窗口聚合（不含 decision）',
  KEY idx_device_time (device_id, event_time) COMMENT 'D·总纲§6.2：设备领券/下单聚合及共享设备图谱（不含 decision）',
  KEY idx_ip_time (ip, event_time) COMMENT 'I·总纲§6.2：IP 领券聚合及关联账号图谱（不含 decision）',
  KEY idx_phone_time (phone, event_time) COMMENT 'P·总纲§6.2：手机号双窗口退款率聚合（不含 decision）',
  KEY idx_address_time (address, event_time) COMMENT 'A·总纲§6.2：收货地址 30 天退款去重聚合（不含 decision）',
  KEY idx_case_time_id (case_id, event_time, id) COMMENT '总纲§6.2：案件详情批量加载案内全部事件',
  KEY idx_event_time_id (event_time, id) COMMENT '总纲§6.2：大盘时间段条件聚合、滚屏与降级监控',
  KEY idx_biz_no_type (biz_no, event_type) COMMENT '同一业务单据跨事件联动与恢复前未解除风控锁检查'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='风险事件原始流水、固化证据与可变业务态表';

-- 表职责：事件逐规则命中明细表，支撑去重计分与大盘规则命中排行 TOP 10 统计
CREATE TABLE event_hits (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '命中明细主键 ID',
  event_id BIGINT UNSIGNED NOT NULL COMMENT '所属事件 ID（关联 risk_event.id）',
  rule_version_id BIGINT UNSIGNED NOT NULL COMMENT '命中时刻规则版本 ID（关联 rule_version.id）',
  rule_id BIGINT UNSIGNED NOT NULL COMMENT '规则 ID（关联 risk_rule.id）',
  rule_code VARCHAR(32) NOT NULL COMMENT '规则编码快照',
  rule_name VARCHAR(128) NOT NULL COMMENT '规则名称快照',
  score TINYINT UNSIGNED NOT NULL COMMENT '该规则命中分值快照（1~100）',
  matched_groups JSON NOT NULL COMMENT '命中条件组号及组内条件实值/比较符/比较值明细 JSON',
  event_time DATETIME(3) NOT NULL COMMENT '冗余事件发生时间（UTC，供大盘 TOP 10 按时间范围聚合）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '写入时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_event_rule_version (event_id, rule_version_id) COMMENT '总纲§6.2：单事件对同规则版本去重计分',
  KEY idx_event_time_rule (event_time, rule_id) COMMENT '大盘按时间段单独汇总规则命中排行 TOP 10（避免连接放大金额）',
  KEY idx_rule_event_time (rule_id, event_time) COMMENT '按单条规则统计命中趋势'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='事件逐规则命中明细表';

-- 表职责：案件历次流转动作表（仅写每轮唯一的 reopen/manual_dispose/reverse/archive 动作）；改判放行行同时充当黑名单确认批次锚点
CREATE TABLE case_actions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '动作记录主键 ID（改判放行行即黑名单确认批次 confirm_batch_id）',
  case_id BIGINT UNSIGNED NOT NULL COMMENT '案件 ID（关联 risk_case.id）',
  round_no INT UNSIGNED NOT NULL COMMENT '发生轮次（reopen 记加 1 后新轮次，manual_dispose/reverse/archive 记发生轮次）',
  action_type VARCHAR(32) NOT NULL COMMENT '动作类型：reopen/manual_dispose/reverse/archive（认领/释放仅更新 risk_case 锁字段）',
  conclusion VARCHAR(32) NULL COMMENT '动作结论：manual_pass/manual_reject/manual_reject_blacklist（reopen 与 archive 为 NULL）',
  blacklist_targets JSON NULL COMMENT '拦截并拉黑时勾选的主体清单快照（dimension+value 列表，供同轮幂等语义比对）',
  user_id BIGINT UNSIGNED NOT NULL COMMENT '内部操作人 ID（关联 users.id）',
  username_snapshot VARCHAR(64) NOT NULL COMMENT '操作人用户名快照',
  reason VARCHAR(500) NOT NULL COMMENT '动作原因说明',
  before_state JSON NULL COMMENT '变更前状态快照 JSON',
  after_state JSON NULL COMMENT '变更后状态快照 JSON',
  blacklist_confirm_status VARCHAR(32) NOT NULL DEFAULT 'not_required' COMMENT '黑名单确认状态：not_required/pending/confirmed（仅改判放行有候选时置 pending）',
  blacklist_confirmed_at DATETIME(3) NULL COMMENT '黑名单确认提交时间（UTC）',
  blacklist_confirm_by BIGINT UNSIGNED NULL COMMENT '黑名单确认操作人内部账号 ID（关联 users.id）',
  blacklist_confirm_result JSON NULL COMMENT '候选生效黑名单条目快照及逐项 keep/remove 决策结果 JSON',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '动作发生时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_case_round_action (case_id, round_no, action_type) COMMENT '保证同案同轮次同类流转动作唯一，支撑处置/改判幂等比对',
  KEY idx_case_created (case_id, created_at, id) COMMENT '按案件查询历次流转动作轨迹',
  KEY idx_case_confirm_status (case_id, blacklist_confirm_status) COMMENT '归档前置校验及详情页拉取 pending 黑名单确认批次',
  KEY idx_user_id (user_id) COMMENT '总纲§6.1 关联键索引'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='案件历次关键动作与黑名单确认批次表';

-- 表职责：误杀改判放行后的业务恢复批次表，记录整体两态结果与收尾时间（finished_at 为空表示中断待续办）
CREATE TABLE recovery_batches (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '恢复批次主键 ID',
  batch_no VARCHAR(40) NOT NULL COMMENT '恢复批次业务编号（全局唯一，如 REC202612210001）',
  case_id BIGINT UNSIGNED NOT NULL COMMENT '案件 ID（关联 risk_case.id）',
  case_action_id BIGINT UNSIGNED NOT NULL COMMENT '触发本批次的改判动作 ID（关联 case_actions.id）',
  overall_result VARCHAR(32) NULL COMMENT '整体结果两态：success/failed（NULL 表示进行中或中断未收尾）',
  total_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '需处理对象总数',
  recovered_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '已恢复对象数',
  not_required_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '无需恢复（正常跳过）对象数',
  failed_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '未恢复（失败）对象数',
  initiated_by BIGINT UNSIGNED NOT NULL COMMENT '发起改判的内部审核员账号 ID（关联 users.id）',
  finished_at DATETIME(3) NULL COMMENT '批次收尾时间（UTC；NULL 表示未收尾，归档须校验不存在）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '批次创建时间（UTC）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '批次更新时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_no (batch_no) COMMENT '批次编号唯一检索',
  UNIQUE KEY uk_case_action (case_action_id) COMMENT '保证同一轮改判放行仅创建一个恢复批次',
  KEY idx_case_finished (case_id, finished_at) COMMENT '归档前置校验未收尾批次与案件详情加载恢复记录'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='误杀改判业务恢复批次表';

-- 表职责：业务恢复逐对象明细表，result 为 NULL 表示待执行或中断遗留，唯一键防重复恢复
CREATE TABLE recovery_items (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '恢复明细主键 ID',
  batch_id BIGINT UNSIGNED NOT NULL COMMENT '所属恢复批次 ID（关联 recovery_batches.id）',
  event_id BIGINT UNSIGNED NOT NULL COMMENT '关联原风险事件 ID（关联 risk_event.id）',
  object_type VARCHAR(32) NOT NULL COMMENT '恢复对象类型：order/coupon/after_sale/login',
  object_no VARCHAR(40) NOT NULL COMMENT '业务编号（订单号/领券号/售后号/login 事件号）',
  result VARCHAR(32) NULL COMMENT '单项结果三分类：recovered/not_required/failed（NULL 表示尚未处理）',
  reason VARCHAR(255) NULL COMMENT '未恢复原因或跳过说明',
  processed_at DATETIME(3) NULL COMMENT '本项执行完成时间（UTC）',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '任务初始化时间（UTC）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_object (batch_id, object_type, object_no) COMMENT '总纲§8.4：防止同一批次重复恢复同一业务对象',
  KEY idx_event_id (event_id) COMMENT '按原风险事件回查对应恢复明细'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='误杀改判业务恢复逐对象明细表';

-- ============================================================================
-- 6. 不可篡改审计域（audit_log、audit_head）
-- ============================================================================

-- 表职责：全局只读追加审计日志表，覆盖 9 类关键操作并维护 SHA-256 哈希链（保留 1095 自然日，禁止改删）
CREATE TABLE audit_log (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '审计主键 ID',
  chain_seq BIGINT UNSIGNED NOT NULL COMMENT '全局连续链序号（由 audit_head 串行分配，从 1 起）',
  prev_hash CHAR(64) NOT NULL COMMENT '前一条记录摘要（首条为 64 个 0）',
  record_hash CHAR(64) NOT NULL COMMENT '本条记录与 prev_hash 规范化拼接后的 SHA-256 摘要',
  action_type VARCHAR(32) NOT NULL COMMENT '9 类操作：reopen/reverse/biz_recover/blacklist_remove/archive/rule_change/threshold_change/manual_dispose/list_import',
  user_id BIGINT UNSIGNED NOT NULL COMMENT '内部操作人账号 ID（关联 users.id）',
  username_snapshot VARCHAR(64) NOT NULL COMMENT '操作人用户名快照',
  object_type VARCHAR(32) NOT NULL COMMENT '对象类型：case/rule/threshold/list_entry/list_import_batch',
  object_id VARCHAR(64) NOT NULL COMMENT '业务对象编号或主键字符串（如 CASE202612210009、R-CPN-001）',
  before_json JSON NULL COMMENT '变更前脱敏快照 JSON',
  after_json JSON NULL COMMENT '变更后脱敏快照 JSON（含验证方式、人审基线或重激活明细等附加事实）',
  reason VARCHAR(500) NULL COMMENT '操作原因说明',
  request_id VARCHAR(64) NOT NULL COMMENT '关联请求唯一标识 request_id',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '审计写入时间（UTC，保留 1095 自然日）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_chain_seq (chain_seq) COMMENT '哈希链序号全局唯一与连续性校验',
  KEY idx_action_created_id (action_type, created_at, id) COMMENT '总纲§6.2：审计中心按操作类型筛选倒序分页',
  KEY idx_user_created_id (user_id, created_at, id) COMMENT '总纲§6.2：审计中心按操作人筛选倒序分页',
  KEY idx_object_created_id (object_type, object_id, created_at, id) COMMENT '总纲§6.2：案件级与规则级审计轨迹倒序查询',
  KEY idx_created_id (created_at, id) COMMENT '总纲§6.2：审计中心全局时间倒序分页'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='不可篡改审计日志表（哈希链追加写）';

-- 表职责：审计哈希链头表（固定单行 id=1），写入审计时行锁串行分配链序号并更新最新摘要
CREATE TABLE audit_head (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '链头主键 ID（固定单行 id=1）',
  last_seq BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '当前最新链序号（初始 0）',
  last_hash CHAR(64) NOT NULL COMMENT '当前最新记录 SHA-256 摘要（初始 64 个 0）',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '链头更新时间（UTC）',
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='审计日志哈希链头单行表';

/*
==============================================================================
sql/seed.sql 预置内容清单（仅初始化/重置演示库时由 init_db.py 导入）
------------------------------------------------------------------------------
重要边界（总纲 §10）：
  seed.sql 严禁包含任何风险事件（risk_event / event_hits）、风险案件（risk_case /
  case_actions / recovery_batches / recovery_items）、判定结果、审计流水（audit_log）
  或模拟电商主体与业务单据（buyers / devices / login_history / orders /
  coupon_records / after_sales）。上述全部业务数据与历史事件由
  scripts/simulate_events.py 准备基础主体并经 POST /api/events/ingest 写入。

1. users（4 行）—— 密码统一 123456；password_hash 统一占位 {{BCRYPT_123456}}，
   由 sql/init_db.py 在执行 seed.sql 前使用 bcrypt 动态替换为哈希串，禁止明文入库：
   - id=1 | reviewer_a   | display_name='张审核' | role='reviewer'   | status='active' | token_version=1
   - id=2 | reviewer_b   | display_name='李复核' | role='reviewer'   | status='active' | token_version=1
   - id=3 | strategist_a | display_name='王策略' | role='strategist' | status='active' | token_version=1
   - id=4 | admin_a      | display_name='赵管理' | role='admin'      | status='active' | token_version=1

2. risk_rule（5 行）+ rule_version（5 行）—— 领券场景三条与退款场景两条，
   创建人与操作人均为 strategist_a（user_id=3），初始 version=1、enabled=1、
   change_type='create'、verify_method='simulation'：
   - id=1 | rule_code='R-NET-001' | rule_name='新账号使用代理或机房网络' | event_type='all'
          | score=30 | enabled=1 | version=1
          | 条件：组1 AND（user_reg_age_hours < 24 且 is_proxy_or_idc_ip == true）
   - id=2 | rule_code='R-DEV-001' | rule_name='同设备注册聚集' | event_type='all'
          | score=35 | enabled=1 | version=1
          | 条件：组1 AND（same_device_reg_users_24h >= 3）
   - id=3 | rule_code='R-CPN-001' | rule_name='同设备高频领券' | event_type='coupon_receive'
          | score=35 | enabled=1 | version=1
          | 条件：组1 AND（same_device_coupon_cnt_1h >= 3）
   - id=4 | R-AFS-ADDR | after_sale_apply | same_address_refund_users_30d >= 3 | 45 分
   - id=5 | R-AFS-HIGH | after_sale_apply | same_user_high_value_refund_cnt_7d >= 1 | 25 分
   rule_version 对应写入 5 行只读 v1 初始版本快照（rule_id=1 至 5）。

3. threshold_config（1 行）：
   - id=1 | review_threshold=60 | reject_threshold=80 | version=1
          | change_reason='系统初始化默认阈值' | verify_method='experience'
          | pending_case_baseline=0 | updated_by=3（strategist_a）

4. list_entry（6 行）—— 覆盖黑/白/灰三色、1 组同主体黑白冲突样本（支撑 AC-40）
   及 1 条已过期灰名单（支撑 AC-39），created_by=3（strategist_a）：
   - 行 1（黑名单·永久）：black | device | 'DEV-BLK-001'   | expire_at=NULL             | status='active' | 原因='初始化已知黑产设备'
   - 行 2（黑名单·冲突）：black | ip     | '198.51.100.88' | expire_at=NULL             | status='active' | 原因='初始化黑白冲突样本（黑名单优先拦截）'
   - 行 3（白名单·冲突）：white | ip     | '198.51.100.88' | expire_at=NULL             | status='active' | 原因='初始化黑白冲突样本（与同 IP 黑名单冲突）'
   - 行 4（白名单·永久）：white | user   | 'U-VIP-0001'    | expire_at=NULL             | status='active' | 原因='初始化内部测试白名单买家'
   - 行 5（灰名单·有效）：grey  | phone  | '13900001111'   | expire_at=北京时间创建日加 30 日日末转 UTC    | status='active' | 原因='初始化灰名单默认 30 天观察主体'
   - 行 6（灰名单·已过期）：grey | ip     | '203.0.113.55'  | expire_at=北京时间昨日末转 UTC | status='active' | 原因='初始化已到期灰名单样本（读时派生为 expired）'

5. ip_geo_dict（20 行，满足不少于 16 行要求）—— 覆盖总纲 §8.1 全部网段与五类取值
   （residential/mobile/idc/proxy/unknown），ip_start/ip_end 为 IPv4 无符号整数：
   - 行  1 | 10.0.0.0/8       |  167772160 ~  184549375 | /8  | 上海市/上海市 | residential | 私网基础段默认家庭宽带（演示占位）
   - 行  2 | 10.10.0.0/16     |  168427520 ~  168493055 | /16 | 北京市/北京市 | residential | 演示：北京家庭宽带
   - 行  3 | 10.20.0.0/16     |  169082880 ~  169148415 | /16 | 上海市/上海市 | residential | 演示：上海家庭宽带
   - 行  4 | 10.30.0.0/16     |  169738240 ~  169803775 | /16 | 广东省/深圳市 | mobile      | 演示：深圳蜂窝移动网络
   - 行  5 | 10.40.0.0/16     |  170393600 ~  170459135 | /16 | 浙江省/杭州市 | idc         | 演示：杭州机房网段
   - 行  6 | 10.50.0.0/16     |  171048960 ~  171114495 | /16 | 江苏省/南京市 | proxy       | 演示：南京代理池网段
   - 行  7 | 172.16.0.0/12    | 2886729728 ~ 2887778303 | /12 | 浙江省/杭州市 | mobile      | 私网基础段默认移动网络（演示占位）
   - 行  8 | 172.16.10.0/24   | 2886732288 ~ 2886732543 | /24 | 广东省/广州市 | residential | 演示：广州家庭宽带
   - 行  9 | 172.16.20.0/24   | 2886734848 ~ 2886735103 | /24 | 四川省/成都市 | mobile      | 演示：成都移动网络
   - 行 10 | 172.16.30.0/24   | 2886737408 ~ 2886737663 | /24 | 湖北省/武汉市 | idc         | 演示：武汉机房网段
   - 行 11 | 192.168.0.0/16   | 3232235520 ~ 3232301055 | /16 | 江苏省/苏州市 | residential | 私网基础段默认办公/家庭宽带（演示占位）
   - 行 12 | 192.168.10.0/24  | 3232238080 ~ 3232238335 | /24 | 北京市/北京市 | residential | 演示：北京企业共享Wi-Fi（误杀场景）
   - 行 13 | 192.168.20.0/24  | 3232240640 ~ 3232240895 | /24 | 浙江省/杭州市 | residential | 演示：杭州家庭宽带
   - 行 14 | 192.168.30.0/24  | 3232243200 ~ 3232243455 | /24 | 广东省/深圳市 | proxy       | 演示：深圳代理网段
   - 行 15 | 127.0.0.0/8      | 2130706432 ~ 2147483647 | /8  | 未知/未知 | unknown     | 本地回环保留段
   - 行 16 | 169.254.0.0/16   | 2851995648 ~ 2852061183 | /16 | 未知/未知 | unknown     | 链路本地保留段
   - 行 17 | 192.0.2.0/24     | 3221225984 ~ 3221226239 | /24 | 未知/未知 | unknown     | RFC 5737 TEST-NET-1 文档保留段
   - 行 18 | 198.51.100.0/24  | 3325256704 ~ 3325256959 | /24 | 浙江省/杭州市 | idc         | RFC 5737 TEST-NET-2 文档保留段映射机房
   - 行 19 | 203.0.113.0/24   | 3405803776 ~ 3405804031 | /24 | 广东省/深圳市 | proxy       | RFC 5737 TEST-NET-3 文档保留段映射代理
   - 行 20 | 114.242.0.0/16   | 1928462336 ~ 1928527871 | /16 | 北京市/北京市 | proxy       | PRD 10.1 羊毛党演示场景专用代理地址段

6. audit_head（1 行）：
   - id=1 | last_seq=0 | last_hash='0000000000000000000000000000000000000000000000000000000000000000'（64 个 0）

以上 seed.sql 预置总行数：4 + 5 + 5 + 1 + 6 + 20 + 1 = 42 行。
==============================================================================
*/
