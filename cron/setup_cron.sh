#!/bin/bash
# ops-toolkit 定时任务安装脚本
# 用于自动配置 crontab 定时任务
# 用法: sudo bash setup_cron.sh [install|uninstall|status]

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
CRON_USER="${SUDO_USER:-$(whoami)}"
LOG_DIR="/var/log/ops-toolkit"

# 定时任务配置
# 格式: "cron表达式 脚本名称 配置文件"
CRON_TASKS=(
    "0 2 * * * $PROJECT_DIR/scripts/db_backup.py -c $PROJECT_DIR/config/backup_config.yaml >> $LOG_DIR/db_backup_cron.log 2>&1  # ops-toolkit-db-backup"
    "0 3 * * * $PROJECT_DIR/scripts/log_cleanup.py -c $PROJECT_DIR/config/log_cleanup_config.yaml >> $LOG_DIR/log_cleanup_cron.log 2>&1  # ops-toolkit-log-cleanup"
    "*/5 * * * * $PROJECT_DIR/scripts/health_check.py -c $PROJECT_DIR/config/health_check_config.yaml >> $LOG_DIR/health_check_cron.log 2>&1  # ops-toolkit-health-check"
)

create_log_dir() {
    if [ ! -d "$LOG_DIR" ]; then
        mkdir -p "$LOG_DIR"
        echo "Created log directory: $LOG_DIR"
    fi
}

install_cron() {
    echo "Installing ops-toolkit cron jobs for user: $CRON_USER"

    create_log_dir

    # 移除旧的 ops-toolkit 任务
    remove_cron_silent

    # 添加新任务
    for task in "${CRON_TASKS[@]}"; do
        (crontab -u "$CRON_USER" -l 2>/dev/null; echo "$task") | crontab -u "$CRON_USER" -
        echo "Added cron job: $task"
    done

    echo ""
    echo "Cron jobs installed successfully!"
    echo "Current crontab for $CRON_USER:"
    crontab -u "$CRON_USER" -l | grep "ops-toolkit"
}

uninstall_cron() {
    echo "Removing ops-toolkit cron jobs for user: $CRON_USER"
    remove_cron_silent
    echo "Cron jobs removed successfully!"
}

remove_cron_silent() {
    crontab -u "$CRON_USER" -l 2>/dev/null | grep -v "ops-toolkit" | crontab -u "$CRON_USER" - 2>/dev/null || true
}

show_status() {
    echo "Current ops-toolkit cron jobs for $CRON_USER:"
    echo "-------------------------------------------"
    if crontab -u "$CRON_USER" -l 2>/dev/null | grep -q "ops-toolkit"; then
        crontab -u "$CRON_USER" -l | grep "ops-toolkit"
    else
        echo "No ops-toolkit cron jobs found."
    fi
    echo ""
    echo "Log directory: $LOG_DIR"
    if [ -d "$LOG_DIR" ]; then
        ls -lh "$LOG_DIR/"
    else
        echo "Log directory does not exist."
    fi
}

case "${1:-}" in
    install)
        install_cron
        ;;
    uninstall|remove)
        uninstall_cron
        ;;
    status|show)
        show_status
        ;;
    *)
        echo "Usage: $0 {install|uninstall|status}"
        echo ""
        echo "Commands:"
        echo "  install    - Install cron jobs for all ops-toolkit scripts"
        echo "  uninstall  - Remove all ops-toolkit cron jobs"
        echo "  status     - Show current ops-toolkit cron jobs and log status"
        exit 1
        ;;
esac
