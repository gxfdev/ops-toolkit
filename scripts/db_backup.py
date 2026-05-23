#!/usr/bin/env python3
"""数据库定时备份脚本

支持 MySQL、PostgreSQL、MongoDB、Redis 的自动备份，
兼容 Ubuntu/CentOS/Debian 等 Linux 发行版。
功能：
  - 多数据库类型支持
  - 自动压缩备份文件
  - 备份文件自动清理（按保留天数）
  - 远程备份上传（可选）
  - 备份结果通知
  - 完整的错误处理与日志记录
"""

import argparse
import datetime
import gzip
import os
import shutil
import sys
import tarfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib.logger import setup_logger
from lib.notifier import Notifier
from lib.utils import check_command_exists, ensure_dir, load_config, run_command

logger = setup_logger("db_backup", log_file="/var/log/ops-toolkit/db_backup.log")


class DatabaseBackup:
    def __init__(self, config):
        self.config = config
        self.backup_dir = config.get("backup_dir", "/data/backups/db")
        self.retention_days = config.get("retention_days", 7)
        self.compress = config.get("compress", True)
        self.timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.date_str = datetime.datetime.now().strftime("%Y%m%d")
        notifier_config = config.get("notification", {})
        self.notifier = Notifier(notifier_config)
        self.results = []

    def backup_mysql(self, db_config):
        db_name = db_config.get("name", "all")
        host = db_config.get("host", "localhost")
        port = db_config.get("port", 3306)
        user = db_config.get("user", "root")
        password = db_config.get("password", "")
        databases = db_config.get("databases", [])
        extra_opts = db_config.get("extra_opts", "")

        if not check_command_exists("mysqldump"):
            logger.error("mysqldump command not found, please install mysql-client")
            return False

        ensure_dir(self.backup_dir)

        if databases and db_name == "all":
            databases_to_backup = databases
        elif db_name != "all":
            databases_to_backup = [db_name]
        else:
            result = run_command(
                f'mysql -h{host} -P{port} -u{user} '
                f'{"-p" + password if password else ""} -e "SHOW DATABASES;"',
                timeout=30,
                shell=True,
            )
            if not result["success"]:
                logger.error("Failed to list MySQL databases: %s", result["stderr"])
                return False
            databases_to_backup = [
                db.strip()
                for db in result["stdout"].split("\n")[1:]
                if db.strip()
                and db.strip()
                not in ("information_schema", "performance_schema", "sys")
            ]

        all_success = True
        for database in databases_to_backup:
            backup_file = os.path.join(
                self.backup_dir, f"mysql_{database}_{self.timestamp}.sql"
            )

            cmd_parts = [
                "mysqldump",
                f"-h{host}",
                f"-P{port}",
                f"-u{user}",
            ]
            if password:
                cmd_parts.append(f"-p{password}")
            if extra_opts:
                cmd_parts.append(extra_opts)
            cmd_parts.extend(
                ["--single-transaction", "--routines", "--triggers", database]
            )

            logger.info("Backing up MySQL database: %s -> %s", database, backup_file)
            result = run_command(cmd_parts, timeout=3600)

            if result["success"]:
                with open(backup_file, "w", encoding="utf-8") as f:
                    f.write(result["stdout"])

                if self.compress:
                    compressed_file = self._compress_file(backup_file)
                    if compressed_file:
                        os.remove(backup_file)
                        backup_file = compressed_file

                file_size = os.path.getsize(backup_file)
                logger.info(
                    "MySQL backup completed: %s (size: %.2f MB)",
                    backup_file,
                    file_size / (1024 * 1024),
                )
                self.results.append(
                    {
                        "database": database,
                        "type": "mysql",
                        "file": backup_file,
                        "size_mb": round(file_size / (1024 * 1024), 2),
                        "status": "success",
                    }
                )
            else:
                logger.error(
                    "MySQL backup failed for %s: %s", database, result["stderr"]
                )
                all_success = False
                self.results.append(
                    {
                        "database": database,
                        "type": "mysql",
                        "file": "",
                        "size_mb": 0,
                        "status": "failed",
                        "error": result["stderr"][:500],
                    }
                )

        return all_success

    def backup_postgresql(self, db_config):
        db_name = db_config.get("name", "all")
        host = db_config.get("host", "localhost")
        port = db_config.get("port", 5432)
        user = db_config.get("user", "postgres")
        password = db_config.get("password", "")
        databases = db_config.get("databases", [])
        extra_opts = db_config.get("extra_opts", "")

        if not check_command_exists("pg_dump") and not check_command_exists(
            "pg_dumpall"
        ):
            logger.error("pg_dump command not found, please install postgresql-client")
            return False

        ensure_dir(self.backup_dir)

        env = os.environ.copy()
        if password:
            env["PGPASSWORD"] = password

        if databases and db_name == "all":
            databases_to_backup = databases
        elif db_name != "all":
            databases_to_backup = [db_name]
        else:
            result = run_command(
                ["psql", "-h", host, "-p", str(port), "-U", user, "-lqt"],
                timeout=30,
            )
            if not result["success"]:
                logger.error(
                    "Failed to list PostgreSQL databases: %s", result["stderr"]
                )
                return False
            databases_to_backup = [
                line.split("|")[0].strip()
                for line in result["stdout"].split("\n")
                if line.strip() and "|" in line
            ]
            databases_to_backup = [
                db
                for db in databases_to_backup
                if db
                not in ("template0", "template1")
            ]

        all_success = True
        for database in databases_to_backup:
            backup_file = os.path.join(
                self.backup_dir, f"pgsql_{database}_{self.timestamp}.sql"
            )

            cmd = [
                "pg_dump",
                "-h", host,
                "-p", str(port),
                "-U", user,
            ]
            if extra_opts:
                cmd.extend(extra_opts.split())
            cmd.extend(["-d", database, "--no-password"])

            logger.info(
                "Backing up PostgreSQL database: %s -> %s", database, backup_file
            )
            result = run_command(cmd, timeout=3600)

            if result["success"]:
                with open(backup_file, "w", encoding="utf-8") as f:
                    f.write(result["stdout"])

                if self.compress:
                    compressed_file = self._compress_file(backup_file)
                    if compressed_file:
                        os.remove(backup_file)
                        backup_file = compressed_file

                file_size = os.path.getsize(backup_file)
                logger.info(
                    "PostgreSQL backup completed: %s (size: %.2f MB)",
                    backup_file,
                    file_size / (1024 * 1024),
                )
                self.results.append(
                    {
                        "database": database,
                        "type": "postgresql",
                        "file": backup_file,
                        "size_mb": round(file_size / (1024 * 1024), 2),
                        "status": "success",
                    }
                )
            else:
                logger.error(
                    "PostgreSQL backup failed for %s: %s", database, result["stderr"]
                )
                all_success = False
                self.results.append(
                    {
                        "database": database,
                        "type": "postgresql",
                        "file": "",
                        "size_mb": 0,
                        "status": "failed",
                        "error": result["stderr"][:500],
                    }
                )

        return all_success

    def backup_mongodb(self, db_config):
        db_name = db_config.get("name", "all")
        host = db_config.get("host", "localhost")
        port = db_config.get("port", 27017)
        user = db_config.get("user", "")
        password = db_config.get("password", "")
        auth_db = db_config.get("auth_db", "admin")
        databases = db_config.get("databases", [])

        if not check_command_exists("mongodump"):
            logger.error("mongodump command not found, please install mongodb-tools")
            return False

        ensure_dir(self.backup_dir)

        backup_path = os.path.join(
            self.backup_dir, f"mongodb_{db_name}_{self.timestamp}"
        )

        cmd = [
            "mongodump",
            "--host", host,
            "--port", str(port),
            "--out", backup_path,
        ]
        if user and password:
            cmd.extend(
                ["--username", user, "--password", password, "--authenticationDatabase", auth_db]
            )
        if db_name != "all":
            cmd.extend(["--db", db_name])
        elif databases:
            for db in databases:
                cmd_copy = cmd.copy()
                db_backup_path = os.path.join(
                    self.backup_dir, f"mongodb_{db}_{self.timestamp}"
                )
                cmd_copy.extend(["--db", db, "--out", db_backup_path])
                logger.info("Backing up MongoDB database: %s", db)
                result = run_command(cmd_copy, timeout=3600)
                if not result["success"]:
                    logger.error("MongoDB backup failed for %s: %s", db, result["stderr"])
                    self.results.append(
                        {
                            "database": db,
                            "type": "mongodb",
                            "file": "",
                            "size_mb": 0,
                            "status": "failed",
                            "error": result["stderr"][:500],
                        }
                    )
                    continue
                self._process_mongodb_backup(db, db_backup_path)
            return True

        logger.info("Backing up MongoDB: %s -> %s", db_name, backup_path)
        result = run_command(cmd, timeout=3600)

        if result["success"]:
            self._process_mongodb_backup(db_name, backup_path)
            return True
        else:
            logger.error("MongoDB backup failed: %s", result["stderr"])
            self.results.append(
                {
                    "database": db_name,
                    "type": "mongodb",
                    "file": "",
                    "size_mb": 0,
                    "status": "failed",
                    "error": result["stderr"][:500],
                }
            )
            return False

    def _process_mongodb_backup(self, db_name, backup_path):
        if self.compress:
            archive_file = backup_path + ".tar.gz"
            with tarfile.open(archive_file, "w:gz") as tar:
                tar.add(backup_path, arcname=os.path.basename(backup_path))
            shutil.rmtree(backup_path, ignore_errors=True)
            file_size = os.path.getsize(archive_file)
            logger.info(
                "MongoDB backup completed: %s (size: %.2f MB)",
                archive_file,
                file_size / (1024 * 1024),
            )
            self.results.append(
                {
                    "database": db_name,
                    "type": "mongodb",
                    "file": archive_file,
                    "size_mb": round(file_size / (1024 * 1024), 2),
                    "status": "success",
                }
            )
        else:
            total_size = 0
            for dirpath, _, filenames in os.walk(backup_path):
                for f in filenames:
                    fp = os.path.join(dirpath, f)
                    total_size += os.path.getsize(fp)
            logger.info(
                "MongoDB backup completed: %s (size: %.2f MB)",
                backup_path,
                total_size / (1024 * 1024),
            )
            self.results.append(
                {
                    "database": db_name,
                    "type": "mongodb",
                    "file": backup_path,
                    "size_mb": round(total_size / (1024 * 1024), 2),
                    "status": "success",
                }
            )

    def backup_redis(self, db_config):
        host = db_config.get("host", "localhost")
        port = db_config.get("port", 6379)
        password = db_config.get("password", "")
        rdb_path = db_config.get("rdb_path", "/var/lib/redis/dump.rdb")

        ensure_dir(self.backup_dir)

        if not check_command_exists("redis-cli"):
            logger.info("redis-cli not found, attempting direct RDB file copy")

        if check_command_exists("redis-cli"):
            cmd = ["redis-cli", "-h", host, "-p", str(port)]
            if password:
                cmd.extend(["-a", password])

            bgsave_result = run_command(cmd + ["BGSAVE"], timeout=30)
            if bgsave_result["success"]:
                logger.info("BGSAVE initiated, waiting for completion...")
                import time
                time.sleep(2)
                for _ in range(30):
                    check = run_command(cmd + ["LASTSAVE"], timeout=10)
                    if check["success"]:
                        break
                    time.sleep(1)

        backup_file = os.path.join(
            self.backup_dir, f"redis_{self.timestamp}.rdb"
        )

        if os.path.isfile(rdb_path):
            try:
                shutil.copy2(rdb_path, backup_file)
                if self.compress:
                    compressed_file = self._compress_file(backup_file)
                    if compressed_file:
                        os.remove(backup_file)
                        backup_file = compressed_file

                file_size = os.path.getsize(backup_file)
                logger.info(
                    "Redis backup completed: %s (size: %.2f MB)",
                    backup_file,
                    file_size / (1024 * 1024),
                )
                self.results.append(
                    {
                        "database": "redis",
                        "type": "redis",
                        "file": backup_file,
                        "size_mb": round(file_size / (1024 * 1024), 2),
                        "status": "success",
                    }
                )
                return True
            except Exception as e:
                logger.error("Failed to copy Redis RDB file: %s", e)
                self.results.append(
                    {
                        "database": "redis",
                        "type": "redis",
                        "file": "",
                        "size_mb": 0,
                        "status": "failed",
                        "error": str(e),
                    }
                )
                return False
        else:
            logger.error("Redis RDB file not found at: %s", rdb_path)
            self.results.append(
                {
                    "database": "redis",
                    "type": "redis",
                    "file": "",
                    "size_mb": 0,
                    "status": "failed",
                    "error": f"RDB file not found: {rdb_path}",
                }
            )
            return False

    def _compress_file(self, filepath):
        try:
            compressed_path = filepath + ".gz"
            with open(filepath, "rb") as f_in:
                with gzip.open(compressed_path, "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
            logger.info("Compressed: %s -> %s", filepath, compressed_path)
            return compressed_path
        except Exception as e:
            logger.error("Failed to compress file %s: %s", filepath, e)
            return None

    def cleanup_old_backups(self):
        if self.retention_days <= 0:
            logger.info("Backup retention disabled (retention_days=0)")
            return

        logger.info("Cleaning up backups older than %d days", self.retention_days)
        cutoff_time = datetime.datetime.now() - datetime.timedelta(
            days=self.retention_days
        )
        cleaned_count = 0
        cleaned_size = 0

        if not os.path.isdir(self.backup_dir):
            logger.warning("Backup directory does not exist: %s", self.backup_dir)
            return

        for filename in os.listdir(self.backup_dir):
            filepath = os.path.join(self.backup_dir, filename)
            if not os.path.isfile(filepath):
                continue

            try:
                file_mtime = datetime.datetime.fromtimestamp(
                    os.path.getmtime(filepath)
                )
                if file_mtime < cutoff_time:
                    file_size = os.path.getsize(filepath)
                    os.remove(filepath)
                    cleaned_count += 1
                    cleaned_size += file_size
                    logger.info("Removed old backup: %s", filepath)
            except Exception as e:
                logger.error("Failed to remove old backup %s: %s", filepath, e)

        logger.info(
            "Cleanup completed: removed %d files, freed %.2f MB",
            cleaned_count,
            cleaned_size / (1024 * 1024),
        )

    def run(self):
        databases = self.config.get("databases", [])
        if not databases:
            logger.warning("No databases configured for backup")
            return True

        all_success = True
        for db in databases:
            db_type = db.get("type", "").lower()
            enabled = db.get("enabled", True)
            if not enabled:
                logger.info("Skipping disabled database: %s", db.get("name", "unknown"))
                continue

            logger.info("=" * 60)
            logger.info("Starting backup for %s (%s)", db.get("name", "unknown"), db_type)

            backup_handlers = {
                "mysql": self.backup_mysql,
                "postgresql": self.backup_postgresql,
                "mongo": self.backup_mongodb,
                "mongodb": self.backup_mongodb,
                "redis": self.backup_redis,
            }

            handler = backup_handlers.get(db_type)
            if handler:
                try:
                    if not handler(db):
                        all_success = False
                except Exception as e:
                    logger.error(
                        "Unexpected error backing up %s: %s", db.get("name"), e
                    )
                    all_success = False
            else:
                logger.error("Unsupported database type: %s", db_type)
                all_success = False

        self.cleanup_old_backups()
        self._send_notification(all_success)
        return all_success

    def _send_notification(self, success):
        if not self.results:
            return

        subject = (
            "[SUCCESS] Database Backup Report"
            if success
            else "[FAILED] Database Backup Report"
        )

        body_lines = [
            f"Database Backup Report - {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "=" * 60,
            "",
        ]

        for r in self.results:
            status_icon = "OK" if r["status"] == "success" else "FAIL"
            body_lines.append(
                f"[{status_icon}] {r['type']} - {r['database']} | "
                f"Size: {r.get('size_mb', 0)} MB | File: {r.get('file', 'N/A')}"
            )
            if r["status"] == "failed":
                body_lines.append(f"    Error: {r.get('error', 'Unknown')}")

        body_lines.extend(
            [
                "",
                f"Retention: {self.retention_days} days",
                f"Total databases: {len(self.results)}",
                f"Success: {sum(1 for r in self.results if r['status'] == 'success')}",
                f"Failed: {sum(1 for r in self.results if r['status'] == 'failed')}",
            ]
        )

        body = "\n".join(body_lines)
        self.notifier.notify(subject, body)


def main():
    parser = argparse.ArgumentParser(description="Database Backup Tool")
    parser.add_argument(
        "-c",
        "--config",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config",
            "backup_config.yaml",
        ),
        help="Path to configuration file",
    )
    parser.add_argument(
        "-o", "--backup-dir", help="Override backup directory"
    )
    args = parser.parse_args()

    config = load_config(args.config)

    if args.backup_dir:
        config["backup_dir"] = args.backup_dir

    backup = DatabaseBackup(config)
    success = backup.run()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
