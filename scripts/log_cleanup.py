#!/usr/bin/env python3
"""日志自动清理脚本

可配置保留时间和清理策略，支持多种清理模式。
功能：
  - 按文件修改时间/文件名日期清理
  - 按文件大小清理
  - 支持通配符匹配日志文件
  - 支持日志目录递归扫描
  - 可配置保留文件数量
  - 清理前磁盘空间检查
  - 完整的清理日志记录
  - dry-run 模式预览
"""

import argparse
import datetime
import fnmatch
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib.logger import setup_logger
from lib.notifier import Notifier
from lib.utils import load_config

logger = setup_logger("log_cleanup", log_file="/var/log/ops-toolkit/log_cleanup.log")


class LogCleaner:
    def __init__(self, config):
        self.config = config
        self.rules = config.get("rules", [])
        self.global_retention_days = config.get("retention_days", 30)
        self.min_free_space_gb = config.get("min_free_space_gb", 1)
        self.dry_run = config.get("dry_run", False)
        notifier_config = config.get("notification", {})
        self.notifier = Notifier(notifier_config)
        self.clean_stats = []

    def _get_disk_free_space_gb(self, path):
        try:
            if sys.platform == "win32":
                import ctypes
                free_bytes = ctypes.c_ulonglong(0)
                ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                    ctypes.c_wchar_p(path), None, None, ctypes.pointer(free_bytes)
                )
                return free_bytes.value / (1024**3)
            else:
                stat = os.statvfs(path)
                return (stat.f_bavail * stat.f_frsize) / (1024**3)
        except Exception as e:
            logger.warning("Failed to get disk free space for %s: %s", path, e)
            return float("inf")

    def _parse_date_from_filename(self, filename, pattern=None):
        if pattern:
            match = re.search(pattern, filename)
            if match:
                try:
                    return datetime.datetime.strptime(match.group(1), pattern.replace(".*", "").replace("(", "").replace(")", ""))
                except ValueError:
                    pass

        date_patterns = [
            (r"(\d{4}-\d{2}-\d{2})", "%Y-%m-%d"),
            (r"(\d{4}\d{2}\d{2})", "%Y%m%d"),
            (r"(\d{4}_\d{2}_\d{2})", "%Y_%m_%d"),
            (r"(\d{4}\.\d{2}\.\d{2})", "%Y.%m.%d"),
        ]

        for regex, fmt in date_patterns:
            match = re.search(regex, filename)
            if match:
                try:
                    return datetime.datetime.strptime(match.group(1), fmt)
                except ValueError:
                    continue
        return None

    def _should_clean_by_time(self, filepath, rule):
        retention_days = rule.get("retention_days", self.global_retention_days)
        cutoff_time = datetime.datetime.now() - datetime.timedelta(days=retention_days)

        use_filename_date = rule.get("use_filename_date", False)
        date_pattern = rule.get("date_pattern", None)

        if use_filename_date:
            filename = os.path.basename(filepath)
            file_date = self._parse_date_from_filename(filename, date_pattern)
            if file_date:
                return file_date < cutoff_time

        try:
            file_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(filepath))
            return file_mtime < cutoff_time
        except Exception as e:
            logger.warning("Failed to get mtime for %s: %s", filepath, e)
            return False

    def _should_clean_by_size(self, filepath, rule):
        max_size_mb = rule.get("max_size_mb", 0)
        if max_size_mb <= 0:
            return False

        try:
            file_size_mb = os.path.getsize(filepath) / (1024 * 1024)
            return file_size_mb > max_size_mb
        except Exception as e:
            logger.warning("Failed to get size for %s: %s", filepath, e)
            return False

    def _scan_directory(self, directory, patterns, recursive=True):
        matched_files = []

        if not os.path.isdir(directory):
            logger.warning("Directory does not exist: %s", directory)
            return matched_files

        try:
            if recursive:
                for root, dirs, files in os.walk(directory):
                    for filename in files:
                        for pattern in patterns:
                            if fnmatch.fnmatch(filename, pattern):
                                matched_files.append(os.path.join(root, filename))
                                break
            else:
                for filename in os.listdir(directory):
                    filepath = os.path.join(directory, filename)
                    if os.path.isfile(filepath):
                        for pattern in patterns:
                            if fnmatch.fnmatch(filename, pattern):
                                matched_files.append(filepath)
                                break
        except PermissionError:
            logger.error("Permission denied accessing directory: %s", directory)
        except Exception as e:
            logger.error("Error scanning directory %s: %s", directory, e)

        return matched_files

    def _clean_files(self, files_to_clean, rule_name):
        cleaned_count = 0
        cleaned_size = 0
        errors = []

        for filepath in files_to_clean:
            try:
                file_size = os.path.getsize(filepath)
                if self.dry_run:
                    logger.info("[DRY-RUN] Would remove: %s (%.2f KB)", filepath, file_size / 1024)
                else:
                    os.remove(filepath)
                    logger.info("Removed: %s (%.2f KB)", filepath, file_size / 1024)
                cleaned_count += 1
                cleaned_size += file_size
            except PermissionError:
                error_msg = f"Permission denied: {filepath}"
                logger.error(error_msg)
                errors.append(error_msg)
            except Exception as e:
                error_msg = f"Failed to remove {filepath}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

        return {
            "rule": rule_name,
            "cleaned_count": cleaned_count,
            "cleaned_size_mb": round(cleaned_size / (1024 * 1024), 2),
            "errors": errors,
        }

    def _process_rule(self, rule):
        rule_name = rule.get("name", "unnamed")
        directory = rule.get("directory", "")
        patterns = rule.get("patterns", ["*.log"])
        recursive = rule.get("recursive", True)
        retention_days = rule.get("retention_days", self.global_retention_days)
        max_size_mb = rule.get("max_size_mb", 0)
        keep_count = rule.get("keep_count", 0)
        enabled = rule.get("enabled", True)
        action = rule.get("action", "delete")

        if not enabled:
            logger.info("Skipping disabled rule: %s", rule_name)
            return None

        if not directory:
            logger.warning("No directory specified for rule: %s", rule_name)
            return None

        if not os.path.isdir(directory):
            logger.warning("Directory does not exist: %s (%s)", directory, rule_name)
            return None

        logger.info("Processing rule: %s (directory: %s)", rule_name, directory)

        free_space = self._get_disk_free_space_gb(directory)
        if free_space < self.min_free_space_gb:
            logger.warning(
                "Low disk space (%.2f GB free < %.2f GB minimum) for %s, forcing cleanup",
                free_space,
                self.min_free_space_gb,
                directory,
            )

        matched_files = self._scan_directory(directory, patterns, recursive)
        logger.info("Found %d matching files for rule '%s'", len(matched_files), rule_name)

        files_to_clean = []
        files_to_keep = []

        for filepath in matched_files:
            should_clean = False

            if self._should_clean_by_time(filepath, rule):
                should_clean = True

            if not should_clean and self._should_clean_by_size(filepath, rule):
                should_clean = True

            if should_clean:
                files_to_clean.append(filepath)
            else:
                files_to_keep.append(filepath)

        if keep_count > 0 and len(files_to_keep) > keep_count:
            files_to_keep.sort(key=lambda x: os.path.getmtime(x))
            excess = files_to_keep[: len(files_to_keep) - keep_count]
            files_to_clean.extend(excess)
            files_to_keep = files_to_keep[len(files_to_keep) - keep_count :]

        if action == "compress" and not self.dry_run:
            compressed = self._compress_files(files_to_clean)
            stats = {
                "rule": rule_name,
                "cleaned_count": len(compressed),
                "cleaned_size_mb": 0,
                "errors": [],
            }
        else:
            stats = self._clean_files(files_to_clean, rule_name)

        logger.info(
            "Rule '%s' completed: cleaned %d files (%.2f MB)",
            rule_name,
            stats["cleaned_count"],
            stats["cleaned_size_mb"],
        )
        return stats

    def _compress_files(self, files):
        import gzip
        import shutil

        compressed = []
        for filepath in files:
            try:
                compressed_path = filepath + ".gz"
                if os.path.exists(compressed_path):
                    logger.debug("Compressed file already exists: %s", compressed_path)
                    continue
                with open(filepath, "rb") as f_in:
                    with gzip.open(compressed_path, "wb") as f_out:
                        shutil.copyfileobj(f_in, f_out)
                os.remove(filepath)
                logger.info("Compressed: %s -> %s", filepath, compressed_path)
                compressed.append(filepath)
            except Exception as e:
                logger.error("Failed to compress %s: %s", filepath, e)
        return compressed

    def run(self):
        if not self.rules:
            logger.warning("No cleanup rules configured")
            return True

        if self.dry_run:
            logger.info("=" * 60)
            logger.info("DRY-RUN MODE - No files will be actually removed")
            logger.info("=" * 60)

        all_success = True
        for rule in self.rules:
            try:
                stats = self._process_rule(rule)
                if stats:
                    self.clean_stats.append(stats)
                    if stats["errors"]:
                        all_success = False
            except Exception as e:
                logger.error("Error processing rule %s: %s", rule.get("name", "unknown"), e)
                all_success = False

        self._send_notification(all_success)
        return all_success

    def _send_notification(self, success):
        if not self.clean_stats:
            return

        subject = (
            "[SUCCESS] Log Cleanup Report"
            if success
            else "[WARNING] Log Cleanup Report (with errors)"
        )

        total_cleaned = sum(s["cleaned_count"] for s in self.clean_stats)
        total_size = sum(s["cleaned_size_mb"] for s in self.clean_stats)

        body_lines = [
            f"Log Cleanup Report - {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "=" * 60,
            "",
        ]

        for stats in self.clean_stats:
            body_lines.append(
                f"Rule: {stats['rule']} | Cleaned: {stats['cleaned_count']} files | "
                f"Freed: {stats['cleaned_size_mb']:.2f} MB"
            )
            if stats["errors"]:
                for err in stats["errors"][:5]:
                    body_lines.append(f"  Error: {err}")

        body_lines.extend(
            [
                "",
                f"Total files cleaned: {total_cleaned}",
                f"Total space freed: {total_size:.2f} MB",
                f"Dry-run mode: {'Yes' if self.dry_run else 'No'}",
            ]
        )

        body = "\n".join(body_lines)
        self.notifier.notify(subject, body)


def main():
    parser = argparse.ArgumentParser(description="Log Cleanup Tool")
    parser.add_argument(
        "-c",
        "--config",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config",
            "log_cleanup_config.yaml",
        ),
        help="Path to configuration file",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview what would be cleaned without actually removing files",
    )
    args = parser.parse_args()

    config = load_config(args.config)

    if args.dry_run:
        config["dry_run"] = True

    cleaner = LogCleaner(config)
    success = cleaner.run()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
