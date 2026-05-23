#!/usr/bin/env python3
"""服务器健康检查脚本

全面监控服务器运行状态，包括 CPU、内存、磁盘、网络、服务状态等。
功能：
  - CPU 使用率与负载检查
  - 内存使用率检查
  - 磁盘空间检查（支持多分区）
  - 磁盘 I/O 检查
  - 网络连通性检查
  - 系统服务状态检查
  - 进程存活检查
  - 端口监听检查
  - SSL 证书过期检查
  - 自定义阈值配置
  - 健康报告生成与通知
"""

import argparse
import datetime
import json
import os
import re
import socket
import ssl
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib.logger import setup_logger
from lib.notifier import Notifier
from lib.utils import get_os_info, load_config, run_command

logger = setup_logger("health_check", log_file="/var/log/ops-toolkit/health_check.log")


class HealthChecker:
    def __init__(self, config):
        self.config = config
        self.checks = config.get("checks", {})
        self.thresholds = config.get("thresholds", {})
        self.notifier_config = config.get("notification", {})
        self.notifier = Notifier(self.notifier_config)
        self.results = []
        self.warnings = []
        self.criticals = []

    def _add_result(self, category, item, status, message, value=None, threshold=None):
        result = {
            "category": category,
            "item": item,
            "status": status,
            "message": message,
            "value": value,
            "threshold": threshold,
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.results.append(result)

        if status == "warning":
            self.warnings.append(result)
        elif status == "critical":
            self.criticals.append(result)

        return result

    def check_cpu(self):
        if not self.checks.get("cpu", {}).get("enabled", True):
            return

        logger.info("Checking CPU usage...")
        threshold = self.thresholds.get("cpu_warning", 80)
        critical_threshold = self.thresholds.get("cpu_critical", 95)

        try:
            result = run_command(
                ["cat", "/proc/stat"], timeout=5
            )
            if not result["success"]:
                self._add_result("cpu", "usage", "unknown", "Failed to read /proc/stat")
                return

            lines = result["stdout"].strip().split("\n")
            cpu_line = lines[0]
            parts = cpu_line.split()
            idle1 = int(parts[4])
            total1 = sum(int(x) for x in parts[1:])

            import time
            time.sleep(1)

            result = run_command(["cat", "/proc/stat"], timeout=5)
            lines = result["stdout"].strip().split("\n")
            cpu_line = lines[0]
            parts = cpu_line.split()
            idle2 = int(parts[4])
            total2 = sum(int(x) for x in parts[1:])

            idle_diff = idle2 - idle1
            total_diff = total2 - total1
            cpu_usage = (1 - idle_diff / total_diff) * 100 if total_diff > 0 else 0

            if cpu_usage >= critical_threshold:
                self._add_result(
                    "cpu", "usage", "critical",
                    f"CPU usage is critically high: {cpu_usage:.1f}%",
                    value=f"{cpu_usage:.1f}%",
                    threshold=f"{critical_threshold}%",
                )
            elif cpu_usage >= threshold:
                self._add_result(
                    "cpu", "usage", "warning",
                    f"CPU usage is high: {cpu_usage:.1f}%",
                    value=f"{cpu_usage:.1f}%",
                    threshold=f"{threshold}%",
                )
            else:
                self._add_result(
                    "cpu", "usage", "ok",
                    f"CPU usage is normal: {cpu_usage:.1f}%",
                    value=f"{cpu_usage:.1f}%",
                )
        except Exception as e:
            self._add_result("cpu", "usage", "unknown", f"Failed to check CPU: {e}")

        self._check_load_average()

    def _check_load_average(self):
        try:
            result = run_command(["cat", "/proc/loadavg"], timeout=5)
            if not result["success"]:
                return

            load_parts = result["stdout"].split()
            load_1 = float(load_parts[0])
            load_5 = float(load_parts[1])
            load_15 = float(load_parts[2])

            cpu_count = os.cpu_count() or 1
            load_threshold = self.thresholds.get("load_avg_per_cpu", 1.5) * cpu_count

            if load_1 > load_threshold:
                self._add_result(
                    "cpu", "load_average", "warning",
                    f"Load average is high: {load_1:.2f}, {load_5:.2f}, {load_15:.2f} (threshold: {load_threshold:.2f})",
                    value=f"{load_1:.2f}/{load_5:.2f}/{load_15:.2f}",
                    threshold=f"{load_threshold:.2f}",
                )
            else:
                self._add_result(
                    "cpu", "load_average", "ok",
                    f"Load average is normal: {load_1:.2f}, {load_5:.2f}, {load_15:.2f}",
                    value=f"{load_1:.2f}/{load_5:.2f}/{load_15:.2f}",
                )
        except Exception as e:
            logger.warning("Failed to check load average: %s", e)

    def check_memory(self):
        if not self.checks.get("memory", {}).get("enabled", True):
            return

        logger.info("Checking memory usage...")
        threshold = self.thresholds.get("memory_warning", 80)
        critical_threshold = self.thresholds.get("memory_critical", 95)

        try:
            result = run_command(["free", "-b"], timeout=5)
            if not result["success"]:
                self._add_result("memory", "usage", "unknown", "Failed to run free command")
                return

            lines = result["stdout"].strip().split("\n")
            mem_line = None
            for line in lines[1:]:
                if line.startswith("Mem:"):
                    mem_line = line
                    break

            if not mem_line:
                self._add_result("memory", "usage", "unknown", "Failed to parse memory info")
                return

            parts = mem_line.split()
            total = int(parts[1])
            used = int(parts[2])
            available = int(parts[6]) if len(parts) > 6 else total - used

            usage_percent = ((total - available) / total) * 100 if total > 0 else 0

            if usage_percent >= critical_threshold:
                self._add_result(
                    "memory", "usage", "critical",
                    f"Memory usage is critically high: {usage_percent:.1f}% "
                    f"(used: {self._format_bytes(total - available)}, "
                    f"total: {self._format_bytes(total)})",
                    value=f"{usage_percent:.1f}%",
                    threshold=f"{critical_threshold}%",
                )
            elif usage_percent >= threshold:
                self._add_result(
                    "memory", "usage", "warning",
                    f"Memory usage is high: {usage_percent:.1f}% "
                    f"(used: {self._format_bytes(total - available)}, "
                    f"total: {self._format_bytes(total)})",
                    value=f"{usage_percent:.1f}%",
                    threshold=f"{threshold}%",
                )
            else:
                self._add_result(
                    "memory", "usage", "ok",
                    f"Memory usage is normal: {usage_percent:.1f}% "
                    f"(used: {self._format_bytes(total - available)}, "
                    f"total: {self._format_bytes(total)})",
                    value=f"{usage_percent:.1f}%",
                )

            swap_line = None
            for line in lines[1:]:
                if line.startswith("Swap:"):
                    swap_line = line
                    break

            if swap_line:
                swap_parts = swap_line.split()
                swap_total = int(swap_parts[1])
                swap_used = int(swap_parts[2])
                if swap_total > 0:
                    swap_percent = (swap_used / swap_total) * 100
                    swap_threshold = self.thresholds.get("swap_warning", 50)
                    if swap_percent >= swap_threshold:
                        self._add_result(
                            "memory", "swap", "warning",
                            f"Swap usage is high: {swap_percent:.1f}% "
                            f"(used: {self._format_bytes(swap_used)}, "
                            f"total: {self._format_bytes(swap_total)})",
                            value=f"{swap_percent:.1f}%",
                            threshold=f"{swap_threshold}%",
                        )
                    else:
                        self._add_result(
                            "memory", "swap", "ok",
                            f"Swap usage is normal: {swap_percent:.1f}%",
                            value=f"{swap_percent:.1f}%",
                        )

        except Exception as e:
            self._add_result("memory", "usage", "unknown", f"Failed to check memory: {e}")

    def check_disk(self):
        if not self.checks.get("disk", {}).get("enabled", True):
            return

        logger.info("Checking disk space...")
        threshold = self.thresholds.get("disk_warning", 80)
        critical_threshold = self.thresholds.get("disk_critical", 95)

        check_paths = self.checks.get("disk", {}).get("paths", ["/"])

        try:
            result = run_command(["df", "-B1", "-P"], timeout=10)
            if not result["success"]:
                self._add_result("disk", "space", "unknown", "Failed to run df command")
                return

            lines = result["stdout"].strip().split("\n")
            for line in lines[1:]:
                parts = line.split()
                if len(parts) < 6:
                    continue

                mount_point = parts[5]
                if mount_point not in check_paths and "/" not in check_paths:
                    continue

                total = int(parts[1])
                used = int(parts[2])
                available = int(parts[3])
                percent = int(parts[4].replace("%", ""))

                if percent >= critical_threshold:
                    self._add_result(
                        "disk", f"space({mount_point})", "critical",
                        f"Disk usage is critically high on {mount_point}: {percent}% "
                        f"(used: {self._format_bytes(used)}, "
                        f"total: {self._format_bytes(total)}, "
                        f"available: {self._format_bytes(available)})",
                        value=f"{percent}%",
                        threshold=f"{critical_threshold}%",
                    )
                elif percent >= threshold:
                    self._add_result(
                        "disk", f"space({mount_point})", "warning",
                        f"Disk usage is high on {mount_point}: {percent}% "
                        f"(used: {self._format_bytes(used)}, "
                        f"total: {self._format_bytes(total)}, "
                        f"available: {self._format_bytes(available)})",
                        value=f"{percent}%",
                        threshold=f"{threshold}%",
                    )
                else:
                    self._add_result(
                        "disk", f"space({mount_point})", "ok",
                        f"Disk usage is normal on {mount_point}: {percent}% "
                        f"(available: {self._format_bytes(available)})",
                        value=f"{percent}%",
                    )

            inode_threshold = self.thresholds.get("inode_warning", 80)
            if inode_threshold > 0:
                result = run_command(["df", "-i", "-P"], timeout=10)
                if result["success"]:
                    lines = result["stdout"].strip().split("\n")
                    for line in lines[1:]:
                        parts = line.split()
                        if len(parts) < 6:
                            continue
                        mount_point = parts[5]
                        if mount_point not in check_paths and "/" not in check_paths:
                            continue
                        iused = parts[2]
                        ipercent = int(parts[4].replace("%", ""))
                        if ipercent >= inode_threshold:
                            self._add_result(
                                "disk", f"inodes({mount_point})", "warning",
                                f"Inode usage is high on {mount_point}: {ipercent}% (used: {iused})",
                                value=f"{ipercent}%",
                                threshold=f"{inode_threshold}%",
                            )

        except Exception as e:
            self._add_result("disk", "space", "unknown", f"Failed to check disk: {e}")

    def check_services(self):
        services_config = self.checks.get("services", {})
        if not services_config.get("enabled", True):
            return

        services = services_config.get("list", [])
        if not services:
            return

        logger.info("Checking service status...")
        os_info = get_os_info()
        distro = os_info.get("distro", "").lower()
        use_systemctl = distro not in ("ubuntu",) or os.path.exists("/bin/systemctl")

        for service in services:
            service_name = service if isinstance(service, str) else service.get("name", "")
            expected_status = "active" if isinstance(service, str) else service.get("expected", "active")

            if use_systemctl:
                result = run_command(
                    ["systemctl", "is-active", service_name], timeout=10
                )
            else:
                result = run_command(
                    ["service", service_name, "status"], timeout=10
                )

            is_active = result["success"] and "active" in result["stdout"].lower()

            if expected_status == "active" and not is_active:
                self._add_result(
                    "service", service_name, "critical",
                    f"Service {service_name} is not running (status: {result['stdout'] or result['stderr']})",
                )
            elif expected_status != "active" and is_active:
                self._add_result(
                    "service", service_name, "warning",
                    f"Service {service_name} is running but expected to be stopped",
                )
            else:
                self._add_result(
                    "service", service_name, "ok",
                    f"Service {service_name} is running",
                )

    def check_processes(self):
        processes_config = self.checks.get("processes", {})
        if not processes_config.get("enabled", True):
            return

        processes = processes_config.get("list", [])
        if not processes:
            return

        logger.info("Checking process status...")

        for proc in processes:
            proc_name = proc.get("name", "")
            min_count = proc.get("min_count", 1)
            max_count = proc.get("max_count", 0)

            result = run_command(
                ["pgrep", "-c", proc_name], timeout=10
            )

            if result["success"]:
                count = int(result["stdout"].strip())
            else:
                count = 0

            if count < min_count:
                self._add_result(
                    "process", proc_name, "critical",
                    f"Process {proc_name} count ({count}) is below minimum ({min_count})",
                    value=str(count),
                    threshold=f"min={min_count}",
                )
            elif max_count > 0 and count > max_count:
                self._add_result(
                    "process", proc_name, "warning",
                    f"Process {proc_name} count ({count}) exceeds maximum ({max_count})",
                    value=str(count),
                    threshold=f"max={max_count}",
                )
            else:
                self._add_result(
                    "process", proc_name, "ok",
                    f"Process {proc_name} is running (count: {count})",
                    value=str(count),
                )

    def check_ports(self):
        ports_config = self.checks.get("ports", {})
        if not ports_config.get("enabled", True):
            return

        ports = ports_config.get("list", [])
        if not ports:
            return

        logger.info("Checking port status...")

        for port_item in ports:
            port = port_item.get("port", 0)
            host = port_item.get("host", "localhost")
            expected = port_item.get("expected", "open")
            timeout = port_item.get("timeout", 3)

            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                result = sock.connect_ex((host, port))
                sock.close()
                is_open = result == 0
            except Exception:
                is_open = False

            if expected == "open" and not is_open:
                self._add_result(
                    "port", f"{host}:{port}", "critical",
                    f"Port {port} on {host} is not open",
                )
            elif expected == "closed" and is_open:
                self._add_result(
                    "port", f"{host}:{port}", "warning",
                    f"Port {port} on {host} is open but expected to be closed",
                )
            else:
                self._add_result(
                    "port", f"{host}:{port}", "ok",
                    f"Port {port} on {host} is {'open' if is_open else 'closed'} (as expected)",
                )

    def check_network(self):
        network_config = self.checks.get("network", {})
        if not network_config.get("enabled", True):
            return

        targets = network_config.get("targets", [])
        if not targets:
            return

        logger.info("Checking network connectivity...")

        for target in targets:
            host = target.get("host", "")
            port = target.get("port", 0)
            timeout = target.get("timeout", 5)
            protocol = target.get("protocol", "tcp")

            if not host:
                continue

            if protocol == "icmp" or port == 0:
                result = run_command(
                    ["ping", "-c", "3", "-W", str(timeout), host], timeout=timeout + 5
                )
                if result["success"]:
                    latency = self._parse_ping_latency(result["stdout"])
                    self._add_result(
                        "network", f"icmp:{host}", "ok",
                        f"Host {host} is reachable (latency: {latency})",
                        value=latency,
                    )
                else:
                    self._add_result(
                        "network", f"icmp:{host}", "critical",
                        f"Host {host} is unreachable",
                    )
            else:
                try:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.settimeout(timeout)
                    start = datetime.datetime.now()
                    sock.connect((host, port))
                    end = datetime.datetime.now()
                    sock.close()
                    latency = f"{(end - start).total_seconds() * 1000:.1f}ms"
                    self._add_result(
                        "network", f"tcp:{host}:{port}", "ok",
                        f"Connection to {host}:{port} successful (latency: {latency})",
                        value=latency,
                    )
                except Exception as e:
                    self._add_result(
                        "network", f"tcp:{host}:{port}", "critical",
                        f"Connection to {host}:{port} failed: {e}",
                    )

    def check_ssl(self):
        ssl_config = self.checks.get("ssl", {})
        if not ssl_config.get("enabled", True):
            return

        certificates = ssl_config.get("certificates", [])
        if not certificates:
            return

        logger.info("Checking SSL certificates...")

        for cert in certificates:
            domain = cert.get("domain", "")
            port = cert.get("port", 443)
            warning_days = cert.get("warning_days", 30)
            critical_days = cert.get("critical_days", 7)

            if not domain:
                continue

            try:
                context = ssl.create_default_context()
                conn = context.wrap_socket(
                    socket.socket(socket.AF_INET), server_hostname=domain
                )
                conn.settimeout(10)
                conn.connect((domain, port))
                cert_info = conn.getpeercert()
                conn.close()

                expire_date = datetime.datetime.strptime(
                    cert_info["notAfter"], "%b %d %H:%M:%S %Y %Z"
                )
                days_left = (expire_date - datetime.datetime.utcnow()).days

                if days_left <= critical_days:
                    self._add_result(
                        "ssl", domain, "critical",
                        f"SSL certificate for {domain} expires in {days_left} days ({expire_date.strftime('%Y-%m-%d')})",
                        value=f"{days_left} days",
                        threshold=f"{critical_days} days",
                    )
                elif days_left <= warning_days:
                    self._add_result(
                        "ssl", domain, "warning",
                        f"SSL certificate for {domain} expires in {days_left} days ({expire_date.strftime('%Y-%m-%d')})",
                        value=f"{days_left} days",
                        threshold=f"{warning_days} days",
                    )
                else:
                    self._add_result(
                        "ssl", domain, "ok",
                        f"SSL certificate for {domain} is valid (expires in {days_left} days)",
                        value=f"{days_left} days",
                    )
            except Exception as e:
                self._add_result(
                    "ssl", domain, "unknown",
                    f"Failed to check SSL certificate for {domain}: {e}",
                )

    def check_custom_commands(self):
        custom_config = self.checks.get("custom_commands", {})
        if not custom_config.get("enabled", True):
            return

        commands = custom_config.get("list", [])
        if not commands:
            return

        logger.info("Running custom health check commands...")

        for cmd_config in commands:
            name = cmd_config.get("name", "unnamed")
            command = cmd_config.get("command", "")
            expected_exit_code = cmd_config.get("expected_exit_code", 0)
            expected_output = cmd_config.get("expected_output", "")
            timeout = cmd_config.get("timeout", 30)

            if not command:
                continue

            result = run_command(command, timeout=timeout, shell=True)

            if result["returncode"] != expected_exit_code:
                self._add_result(
                    "custom", name, "critical",
                    f"Custom check '{name}' failed: exit code {result['returncode']} (expected {expected_exit_code})",
                )
            elif expected_output and expected_output not in result["stdout"]:
                self._add_result(
                    "custom", name, "warning",
                    f"Custom check '{name}' output does not contain expected string",
                )
            else:
                self._add_result(
                    "custom", name, "ok",
                    f"Custom check '{name}' passed",
                )

    def _parse_ping_latency(self, output):
        try:
            match = re.search(r"min/avg/max/mdev = ([\d.]+)/([\d.]+)/([\d.]+)", output)
            if match:
                return f"min={match.group(1)}ms avg={match.group(2)}ms max={match.group(3)}ms"
        except Exception:
            pass
        return "unknown"

    @staticmethod
    def _format_bytes(size):
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if size < 1024:
                return f"{size:.1f}{unit}"
            size /= 1024
        return f"{size:.1f}PB"

    def run(self):
        logger.info("=" * 60)
        logger.info("Starting health check...")
        logger.info("=" * 60)

        check_methods = [
            self.check_cpu,
            self.check_memory,
            self.check_disk,
            self.check_services,
            self.check_processes,
            self.check_ports,
            self.check_network,
            self.check_ssl,
            self.check_custom_commands,
        ]

        for method in check_methods:
            try:
                method()
            except Exception as e:
                logger.error("Error in %s: %s", method.__name__, e)

        overall_status = "ok"
        if self.criticals:
            overall_status = "critical"
        elif self.warnings:
            overall_status = "warning"

        self._print_report()
        self._send_notification(overall_status)

        logger.info("Health check completed: %s", overall_status.upper())
        return overall_status != "critical"

    def _print_report(self):
        print("\n" + "=" * 70)
        print(f"  Server Health Check Report - {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("=" * 70)

        categories = {}
        for r in self.results:
            cat = r["category"]
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(r)

        for category, items in categories.items():
            print(f"\n  [{category.upper()}]")
            for item in items:
                status_icon = {"ok": "  OK ", "warning": " WARN", "critical": " CRIT", "unknown": " UNKN"}.get(
                    item["status"], "  ?? "
                )
                print(f"    {status_icon}  {item['item']}: {item['message']}")

        print("\n" + "-" * 70)
        ok_count = len([r for r in self.results if r["status"] == "ok"])
        warn_count = len(self.warnings)
        crit_count = len(self.criticals)
        total = len(self.results)
        print(f"  Summary: {total} checks | OK: {ok_count} | Warning: {warn_count} | Critical: {crit_count}")
        print("=" * 70 + "\n")

    def _send_notification(self, overall_status):
        if overall_status == "ok" and not self.notifier_config.get("notify_on_ok", False):
            return

        subject_map = {
            "ok": "[OK] Server Health Check",
            "warning": "[WARNING] Server Health Check",
            "critical": "[CRITICAL] Server Health Check",
        }
        subject = subject_map.get(overall_status, "[UNKNOWN] Server Health Check")

        hostname = socket.gethostname()
        body_lines = [
            f"Server Health Check Report - {hostname}",
            f"Time: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Overall Status: {overall_status.upper()}",
            "",
        ]

        if self.criticals:
            body_lines.append("CRITICAL ISSUES:")
            for r in self.criticals:
                body_lines.append(f"  - [{r['category']}] {r['item']}: {r['message']}")
            body_lines.append("")

        if self.warnings:
            body_lines.append("WARNINGS:")
            for r in self.warnings:
                body_lines.append(f"  - [{r['category']}] {r['item']}: {r['message']}")
            body_lines.append("")

        ok_count = len([r for r in self.results if r["status"] == "ok"])
        body_lines.append(f"Total checks: {len(self.results)} | OK: {ok_count} | Warning: {len(self.warnings)} | Critical: {len(self.criticals)}")

        body = "\n".join(body_lines)
        self.notifier.notify(subject, body)

    def export_json(self, filepath):
        report = {
            "hostname": socket.gethostname(),
            "timestamp": datetime.datetime.now().isoformat(),
            "overall_status": "critical" if self.criticals else ("warning" if self.warnings else "ok"),
            "results": self.results,
            "summary": {
                "total": len(self.results),
                "ok": len([r for r in self.results if r["status"] == "ok"]),
                "warning": len(self.warnings),
                "critical": len(self.criticals),
            },
        }
        try:
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2, ensure_ascii=False)
            logger.info("Health report exported to %s", filepath)
        except Exception as e:
            logger.error("Failed to export report: %s", e)


def main():
    parser = argparse.ArgumentParser(description="Server Health Check Tool")
    parser.add_argument(
        "-c",
        "--config",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config",
            "health_check_config.yaml",
        ),
        help="Path to configuration file",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        help="Export report to JSON file",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    checker = HealthChecker(config)
    success = checker.run()

    if args.json_output:
        checker.export_json(args.json_output)

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
