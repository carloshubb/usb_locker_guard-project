import ctypes
import os
import subprocess
import sys

SERVICE_EXE = "usb_bitlocker_guard_service.exe"


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def relaunch_as_admin():
    params = " ".join(f'"{arg}"' for arg in sys.argv)
    ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        sys.executable,
        params,
        None,
        1
    )


def run_command(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True, shell=False)
    return result


def main():
    if not is_admin():
        relaunch_as_admin()
        return

    base_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    service_path = os.path.join(base_dir, SERVICE_EXE)

    if not os.path.exists(service_path):
        ctypes.windll.user32.MessageBoxW(
            None,
            f"File not found:\n{service_path}",
            "USB BitLocker Guard Installer",
            0x10
        )
        return

    install_result = run_command([service_path, "install"])
    if install_result.returncode != 0 and "already exists" not in (
        (install_result.stdout or "") + (install_result.stderr or "")
    ).lower():
        ctypes.windll.user32.MessageBoxW(
            None,
            f"Install failed.\n\nSTDOUT:\n{install_result.stdout}\n\nSTDERR:\n{install_result.stderr}",
            "USB BitLocker Guard Installer",
            0x10
        )
        return

    start_result = run_command([service_path, "start"])
    if start_result.returncode != 0 and "already running" not in (
        (start_result.stdout or "") + (start_result.stderr or "")
    ).lower():
        ctypes.windll.user32.MessageBoxW(
            None,
            f"Start failed.\n\nSTDOUT:\n{start_result.stdout}\n\nSTDERR:\n{start_result.stderr}",
            "USB BitLocker Guard Installer",
            0x10
        )
        return

    ctypes.windll.user32.MessageBoxW(
        None,
        "USB BitLocker Guard service installed and started successfully.",
        "USB BitLocker Guard Installer",
        0x40
    )


if __name__ == "__main__":
    main()