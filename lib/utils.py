import os
import platform
import subprocess
import sys

import yaml

from .logger import setup_logger

logger = setup_logger("utils")


def load_config(config_path):
    if not os.path.isfile(config_path):
        logger.error("Configuration file not found: %s", config_path)
        sys.exit(1)

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
        logger.info("Configuration loaded from %s", config_path)
        return config or {}
    except yaml.YAMLError as e:
        logger.error("Failed to parse configuration file %s: %s", config_path, e)
        sys.exit(1)
    except Exception as e:
        logger.error("Failed to read configuration file %s: %s", config_path, e)
        sys.exit(1)


def get_os_info():
    info = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "distro": "unknown",
        "distro_version": "unknown",
    }

    try:
        if os.path.isfile("/etc/os-release"):
            with open("/etc/os-release", "r", encoding="utf-8") as f:
                os_release = {}
                for line in f:
                    line = line.strip()
                    if "=" in line:
                        key, _, value = line.partition("=")
                        os_release[key] = value.strip('"')
                info["distro"] = os_release.get("ID", "unknown")
                info["distro_version"] = os_release.get("VERSION_ID", "unknown")
                info["distro_name"] = os_release.get("NAME", "unknown")
        elif os.path.isfile("/etc/redhat-release"):
            with open("/etc/redhat-release", "r", encoding="utf-8") as f:
                content = f.read().strip()
                info["distro"] = "rhel"
                info["distro_name"] = content
                parts = content.split()
                for i, part in enumerate(parts):
                    if part == "release" and i + 1 < len(parts):
                        info["distro_version"] = parts[i + 1]
    except Exception as e:
        logger.warning("Failed to detect OS distribution: %s", e)

    return info


def run_command(cmd, timeout=300, shell=False):
    try:
        if isinstance(cmd, str) and not shell:
            cmd = cmd.split()

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=shell,
        )

        return {
            "returncode": result.returncode,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip(),
            "success": result.returncode == 0,
        }
    except subprocess.TimeoutExpired:
        logger.error("Command timed out after %s seconds: %s", timeout, cmd)
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"Command timed out after {timeout} seconds",
            "success": False,
        }
    except FileNotFoundError:
        logger.error("Command not found: %s", cmd[0] if isinstance(cmd, list) else cmd)
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"Command not found: {cmd[0] if isinstance(cmd, list) else cmd}",
            "success": False,
        }
    except Exception as e:
        logger.error("Failed to execute command %s: %s", cmd, e)
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": str(e),
            "success": False,
        }


def ensure_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        return True
    except Exception as e:
        logger.error("Failed to create directory %s: %s", path, e)
        return False


def get_package_manager():
    os_info = get_os_info()
    distro = os_info.get("distro", "").lower()

    if distro in ("ubuntu", "debian", "linuxmint", "pop"):
        return "apt"
    elif distro in ("centos", "rhel", "rocky", "almalinux", "fedora"):
        return "yum" if "7" in os_info.get("distro_version", "") else "dnf"
    elif distro in ("arch", "manjaro"):
        return "pacman"
    elif distro == "alpine":
        return "apk"
    elif distro == "sles" or distro == "opensuse":
        return "zypper"
    else:
        return "unknown"


def check_command_exists(command):
    result = run_command(["which", command], timeout=5)
    return result["success"]
