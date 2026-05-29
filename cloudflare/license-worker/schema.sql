CREATE TABLE IF NOT EXISTS plan_quotas (
  plan TEXT PRIMARY KEY,
  quota_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS licenses (
  license_key TEXT PRIMARY KEY,
  plan TEXT NOT NULL,
  billing_period TEXT NOT NULL DEFAULT 'manual',
  status TEXT NOT NULL DEFAULT 'active',
  device_limit INTEGER NOT NULL DEFAULT 1,
  expires_at INTEGER NOT NULL,
  quota_override_json TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_licenses_status ON licenses(status);
CREATE INDEX IF NOT EXISTS idx_licenses_expires_at ON licenses(expires_at);
CREATE INDEX IF NOT EXISTS idx_licenses_plan ON licenses(plan);

CREATE TABLE IF NOT EXISTS license_devices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  license_key TEXT NOT NULL,
  device_id TEXT NOT NULL,
  app_version TEXT NOT NULL DEFAULT '',
  os TEXT NOT NULL DEFAULT '',
  first_activated_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  UNIQUE(license_key, device_id)
);
CREATE INDEX IF NOT EXISTS idx_license_devices_key ON license_devices(license_key);
CREATE INDEX IF NOT EXISTS idx_license_devices_status ON license_devices(status);

CREATE TABLE IF NOT EXISTS license_orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  license_key TEXT NOT NULL,
  order_no TEXT NOT NULL DEFAULT '',
  amount INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'CNY',
  billing_period TEXT NOT NULL DEFAULT '',
  extend_days INTEGER NOT NULL DEFAULT 0,
  payment_channel TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'paid',
  paid_at INTEGER NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_license_orders_key ON license_orders(license_key);
CREATE INDEX IF NOT EXISTS idx_license_orders_paid_at ON license_orders(paid_at);

CREATE TABLE IF NOT EXISTS license_audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  license_key TEXT NOT NULL DEFAULT '',
  admin_user TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  before_json TEXT NOT NULL DEFAULT '',
  after_json TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_license_audit_key ON license_audit_logs(license_key);
CREATE INDEX IF NOT EXISTS idx_license_audit_created_at ON license_audit_logs(created_at);

CREATE TABLE IF NOT EXISTS ai_gateway_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage_monthly (
  license_key TEXT NOT NULL,
  device_id TEXT NOT NULL,
  period TEXT NOT NULL,
  plan TEXT NOT NULL,
  used_count INTEGER NOT NULL DEFAULT 0,
  limit_count INTEGER NOT NULL DEFAULT 500,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (license_key, device_id, period)
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_monthly_period ON ai_usage_monthly(period);

CREATE TABLE IF NOT EXISTS ai_usage_events (
  id TEXT PRIMARY KEY,
  license_key TEXT NOT NULL,
  device_id TEXT NOT NULL,
  period TEXT NOT NULL,
  plan TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  scenario TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  ok INTEGER NOT NULL,
  error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_events_key ON ai_usage_events(license_key, device_id);
CREATE INDEX IF NOT EXISTS idx_ai_usage_events_created_at ON ai_usage_events(created_at);
