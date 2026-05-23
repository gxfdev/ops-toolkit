# Python 自动运维工具集

一套可直接使用的 Python 运维脚本工具集，实现数据库定时备份、日志自动清理、服务器健康检查等核心运维功能。兼容 Ubuntu、CentOS、Debian 等 Linux 发行版。

## 功能概览

| 工具 | 功能说明 |
|------|----------|
| **db_backup.py** | 数据库定时备份，支持 MySQL、PostgreSQL、MongoDB、Redis |
| **log_cleanup.py** | 日志自动清理，可配置保留时间、清理策略、压缩归档 |
| **health_check.py** | 服务器健康检查，监控 CPU、内存、磁盘、服务、端口、网络、SSL 证书 |

## 环境要求

- **操作系统**: Linux（Ubuntu 16.04+ / CentOS 7+ / Debian 9+ 等）
- **Python**: 3.6+
- **依赖**: PyYAML

### 数据库备份额外要求

| 数据库 | 需要的客户端工具 |
|--------|------------------|
| MySQL | `mysql-client`（提供 `mysqldump`） |
| PostgreSQL | `postgresql-client`（提供 `pg_dump`） |
| MongoDB | `mongodb-tools`（提供 `mongodump`） |
| Redis | `redis-tools`（提供 `redis-cli`，可选） |

## 快速开始

### 1. 克隆仓库

```bash
git clone https://github.com/gxfdev/ops-toolkit.git
cd ops-toolkit
```

### 2. 安装依赖

```bash
pip3 install -r requirements.txt
```

### 3. 配置

复制示例配置文件并根据实际环境修改：

```bash
# 备份配置
cp config/backup_config.yaml.example config/backup_config.yaml

# 日志清理配置
cp config/log_cleanup_config.yaml.example config/log_cleanup_config.yaml

# 健康检查配置
cp config/health_check_config.yaml.example config/health_check_config.yaml
```

### 4. 运行

```bash
# 数据库备份
python3 scripts/db_backup.py -c config/backup_config.yaml

# 日志清理（试运行模式）
python3 scripts/log_cleanup.py -c config/log_cleanup_config.yaml --dry-run

# 日志清理（实际执行）
python3 scripts/log_cleanup.py -c config/log_cleanup_config.yaml

# 健康检查
python3 scripts/health_check.py -c config/health_check_config.yaml

# 健康检查（导出 JSON 报告）
python3 scripts/health_check.py -c config/health_check_config.yaml --json /tmp/health_report.json
```

### 5. 设置定时任务

```bash
# 安装定时任务（自动配置 crontab）
sudo bash cron/setup_cron.sh install

# 查看定时任务状态
sudo bash cron/setup_cron.sh status

# 卸载定时任务
sudo bash cron/setup_cron.sh uninstall
```

默认定时任务配置：

| 工具 | 执行频率 | 说明 |
|------|----------|------|
| db_backup.py | 每天凌晨 2:00 | 数据库自动备份 |
| log_cleanup.py | 每天凌晨 3:00 | 日志自动清理 |
| health_check.py | 每 5 分钟 | 服务器健康检查 |

## 使用说明

### 数据库备份 (db_backup.py)

#### 命令行参数

```
python3 scripts/db_backup.py [选项]

选项:
  -c, --config PATH    配置文件路径（默认: config/backup_config.yaml）
  -o, --backup-dir     覆盖配置中的备份目录
  -h, --help           显示帮助信息
```

#### 配置说明

```yaml
backup_dir: /data/backups/db    # 备份存储目录
retention_days: 7               # 备份保留天数
compress: true                  # 是否压缩备份文件

databases:
  - name: all                   # 数据库名称，"all" 表示所有数据库
    type: mysql                 # 数据库类型: mysql/postgresql/mongodb/redis
    enabled: true               # 是否启用
    host: localhost             # 主机地址
    port: 3306                  # 端口号
    user: root                  # 用户名
    password: ""                # 密码
    databases: []               # 指定备份的数据库列表（仅 MySQL/PostgreSQL）
    extra_opts: ""              # 额外的命令行参数
```

#### MySQL 备份示例

```yaml
databases:
  - name: all
    type: mysql
    enabled: true
    host: localhost
    port: 3306
    user: backup_user
    password: "your_password"
    extra_opts: "--max-allowed-packet=512M --single-transaction"
```

#### PostgreSQL 备份示例

```yaml
databases:
  - name: myapp
    type: postgresql
    enabled: true
    host: localhost
    port: 5432
    user: postgres
    password: "your_password"
```

#### MongoDB 备份示例

```yaml
databases:
  - name: all
    type: mongodb
    enabled: true
    host: localhost
    port: 27017
    user: admin
    password: "your_password"
    auth_db: admin
```

#### Redis 备份示例

```yaml
databases:
  - name: redis
    type: redis
    enabled: true
    host: localhost
    port: 6379
    password: "your_password"
    rdb_path: /var/lib/redis/dump.rdb
```

### 日志清理 (log_cleanup.py)

#### 命令行参数

```
python3 scripts/log_cleanup.py [选项]

选项:
  -c, --config PATH    配置文件路径（默认: config/log_cleanup_config.yaml）
  --dry-run            试运行模式，只预览不实际删除
  -h, --help           显示帮助信息
```

#### 配置说明

```yaml
retention_days: 30              # 全局默认保留天数
min_free_space_gb: 1            # 最低可用磁盘空间
dry_run: false                  # 试运行模式

rules:
  - name: nginx_logs            # 规则名称
    enabled: true               # 是否启用
    directory: /var/log/nginx   # 日志目录
    patterns:                   # 文件匹配模式（支持通配符）
      - "*.log"
      - "*.log.*"
    recursive: false            # 是否递归扫描子目录
    retention_days: 30          # 保留天数
    max_size_mb: 500            # 单文件最大大小（0 表示不限制）
    keep_count: 5               # 至少保留的文件数（0 表示不限制）
    action: delete              # 清理动作: delete 或 compress
    use_filename_date: true     # 是否从文件名解析日期
```

#### 清理策略

- **按时间清理**: 根据文件修改时间或文件名中的日期判断是否过期
- **按大小清理**: 超过 `max_size_mb` 的文件会被清理
- **按数量保留**: 保留最新的 `keep_count` 个文件，清理其余文件
- **压缩归档**: `action: compress` 将日志压缩为 `.gz` 而非删除
- **磁盘保护**: 可用空间低于 `min_free_space_gb` 时强制清理

#### 文件名日期解析

支持以下文件名日期格式：

| 格式 | 示例 |
|------|------|
| YYYY-MM-DD | `app-2024-01-15.log` |
| YYYYMMDD | `app-20240115.log` |
| YYYY_MM_DD | `app-2024_01_15.log` |
| YYYY.MM.DD | `app-2024.01.15.log` |

### 服务器健康检查 (health_check.py)

#### 命令行参数

```
python3 scripts/health_check.py [选项]

选项:
  -c, --config PATH    配置文件路径（默认: config/health_check_config.yaml）
  --json PATH          导出 JSON 格式的检查报告
  -h, --help           显示帮助信息
```

#### 检查项说明

| 检查类别 | 检查内容 | 可配置项 |
|----------|----------|----------|
| CPU | CPU 使用率、系统负载 | warning/critical 阈值 |
| 内存 | 内存使用率、Swap 使用率 | warning/critical 阈值 |
| 磁盘 | 磁盘空间使用率、Inode 使用率 | warning/critical 阈值、监控路径 |
| 服务 | systemd/service 服务状态 | 服务列表及期望状态 |
| 进程 | 进程运行数量 | 进程名、最小/最大数量 |
| 端口 | 端口监听状态 | 端口号、期望状态 |
| 网络 | ICMP/TCP 连通性 | 目标地址、超时时间 |
| SSL | 证书过期时间 | 域名、warning/critical 天数 |
| 自定义 | 自定义命令执行结果 | 命令、期望退出码/输出 |

#### 告警级别

- **OK**: 指标正常
- **WARNING**: 指标超过警告阈值
- **CRITICAL**: 指标超过严重阈值
- **UNKNOWN**: 无法获取指标

#### 输出示例

```
======================================================================
  Server Health Check Report - 2024-01-15 10:30:00
======================================================================

  [CPU]
     OK    usage: CPU usage is normal: 25.3%
     OK    load_average: Load average is normal: 0.52/0.48/0.45

  [MEMORY]
     OK    usage: Memory usage is normal: 45.2% (used: 3.6GB, total: 8.0GB)
     OK    swap: Swap usage is normal: 2.1%

  [DISK]
     OK    space(/): Disk usage is normal on /: 42% (available: 28.5GB)

  [SERVICE]
     OK    sshd: Service sshd is running
     OK    cron: Service cron is running

  [PORT]
     OK    localhost:22: Port 22 on localhost is open (as expected)

  [NETWORK]
     OK    icmp:8.8.8.8: Host 8.8.8.8 is reachable (latency: min=1.2ms avg=1.5ms max=2.1ms)

----------------------------------------------------------------------
  Summary: 8 checks | OK: 8 | Warning: 0 | Critical: 0
======================================================================
```

## 通知配置

所有脚本均支持邮件和 Webhook 两种通知方式：

```yaml
notification:
  enabled: true
  email:
    smtp_host: smtp.example.com
    smtp_port: 465
    smtp_user: alert@example.com
    smtp_pass: "your_password"
    sender: alert@example.com
    receivers:
      - admin@example.com
    use_tls: true
  webhook:
    # 企业微信/钉钉机器人 Webhook 地址
    url: "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY"
```

## 日志文件

脚本运行日志统一存放在 `/var/log/ops-toolkit/` 目录下：

| 日志文件 | 说明 |
|----------|------|
| `db_backup.log` | 数据库备份日志 |
| `log_cleanup.log` | 日志清理日志 |
| `health_check.log` | 健康检查日志 |

日志文件自动轮转，单文件最大 10MB，保留 5 个历史文件。

## 仓库结构

```
ops-toolkit/
├── config/                          # 配置文件目录
│   ├── backup_config.yaml.example   # 数据库备份配置示例
│   ├── log_cleanup_config.yaml.example  # 日志清理配置示例
│   └── health_check_config.yaml.example # 健康检查配置示例
├── cron/                            # 定时任务脚本
│   └── setup_cron.sh                # crontab 安装/卸载脚本
├── lib/                             # 公共库模块
│   ├── __init__.py
│   ├── logger.py                    # 日志模块
│   ├── notifier.py                  # 通知模块
│   └── utils.py                     # 工具函数
├── scripts/                         # 运维脚本
│   ├── db_backup.py                 # 数据库备份脚本
│   ├── log_cleanup.py               # 日志清理脚本
│   └── health_check.py              # 健康检查脚本
├── LICENSE                          # MIT 许可证
├── README.md                        # 项目文档
└── requirements.txt                 # Python 依赖
```

## 常见问题

### 1. 权限问题

```bash
# 确保脚本有执行权限
chmod +x scripts/*.py

# 确保日志目录可写
sudo mkdir -p /var/log/ops-toolkit
sudo chown $(whoami) /var/log/ops-toolkit

# 确保备份目录可写
sudo mkdir -p /data/backups/db
sudo chown $(whoami) /data/backups/db
```

### 2. 数据库客户端未安装

```bash
# Ubuntu/Debian
sudo apt install mysql-client postgresql-client redis-tools

# CentOS/RHEL
sudo yum install mysql postgresql redis

# MongoDB 工具
# Ubuntu/Debian
sudo apt install mongodb-tools
# CentOS/RHEL
sudo yum install mongodb-tools
```

### 3. Python 版本不兼容

```bash
# 检查 Python 版本（需要 3.6+）
python3 --version

# 如果默认 Python3 版本过低，可以指定版本
python3.9 scripts/db_backup.py -c config/backup_config.yaml
```

### 4. crontab 定时任务不执行

- 检查 cron 服务是否运行：`systemctl status cron` 或 `systemctl status crond`
- 检查脚本路径是否为绝对路径
- 检查环境变量：crontab 环境与终端环境不同，可能需要设置 `PATH`
- 查看 cron 日志：`grep CRON /var/log/syslog` 或 `journalctl -u cron`

### 5. 邮件通知发送失败

- 检查 SMTP 服务器地址和端口是否正确
- 检查是否需要使用应用专用密码（如 Gmail、QQ 邮箱）
- 检查防火墙是否放行 SMTP 端口
- 尝试 `use_tls: false` 并使用 25 端口

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
