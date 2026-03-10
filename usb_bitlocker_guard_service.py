import os
import sys
import json
import time
import ctypes
import logging
import string
import subprocess
from logging.handlers import RotatingFileHandler
from typing import Dict, Set, List, Optional

import win32event
import win32service
import win32serviceutil
import servicemanager


SERVICE_NAME = "UsbBitLockerGuard"
SERVICE_DISPLAY_NAME = "USB BitLocker Guard"
SERVICE_DESCRIPTION = (
    "Detects USB removable drives and blocks access unless they are protected with BitLocker."
)

POLL_INTERVAL_SECONDS = 3
LOG_DIR = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "UsbBitLockerGuard")
LOG_FILE = os.path.join(LOG_DIR, "service.log")

DRIVE_REMOVABLE = 2

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ensure_log_dir() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)


def setup_logger() -> logging.Logger:
    ensure_log_dir()
    logger = logging.getLogger(SERVICE_NAME)
    logger.setLevel(logging.INFO)

    if not logger.handlers:
        handler = RotatingFileHandler(LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logger


LOGGER = setup_logger()


def run_command(command: List[str], timeout: int = 20) -> subprocess.CompletedProcess:
    """
    Run a Windows command silently.
    """
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
        shell=False,
    )


def run_powershell(script: str, timeout: int = 20) -> subprocess.CompletedProcess:
    """
    Run a PowerShell script and return the completed process.
    """
    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        script,
    ]
    return run_command(command, timeout=timeout)


def get_drive_type(root_path: str) -> int:
    """
    Return Windows drive type.
    Example root_path: 'E:\\'
    """
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root_path))


def get_logical_drives() -> List[str]:
    """
    Return all currently mounted drive roots like ['C:\\', 'D:\\', 'E:\\']
    """
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()

    for i, letter in enumerate(string.ascii_uppercase):
        if bitmask & (1 << i):
            drives.append(f"{letter}:\\")
    return drives


def get_removable_drives() -> Set[str]:
    """
    Return removable drive letters like {'E:', 'F:'}
    """
    removable = set()

    for root in get_logical_drives():
        try:
            if get_drive_type(root) == DRIVE_REMOVABLE:
                removable.add(root[:2])  # 'E:'
        except Exception as exc:
            LOGGER.error("Failed to inspect drive %s: %s", root, exc)

    return removable


def get_bitlocker_info(drive_letter: str) -> Dict[str, object]:
    """
    Query BitLocker info for a drive using PowerShell Get-BitLockerVolume.

    Returns a dict with keys like:
    {
        "MountPoint": "E:",
        "VolumeStatus": "FullyEncrypted",
        "ProtectionStatus": 1,
        "EncryptionPercentage": 100,
        "VolumeType": "Data"
    }

    If anything fails, returns an empty dict.
    """
    ps_script = rf"""
$ErrorActionPreference = 'Stop'
$v = Get-BitLockerVolume -MountPoint '{drive_letter}'
$v | Select-Object MountPoint, VolumeStatus, ProtectionStatus, EncryptionPercentage, VolumeType |
    ConvertTo-Json -Compress
"""

    try:
        result = run_powershell(ps_script, timeout=20)

        if result.returncode != 0:
            LOGGER.warning(
                "BitLocker query failed for %s | code=%s | stderr=%s",
                drive_letter,
                result.returncode,
                result.stderr.strip(),
            )
            return {}

        output = result.stdout.strip()
        if not output:
            return {}

        data = json.loads(output)
        if isinstance(data, dict):
            return data

        return {}
    except Exception as exc:
        LOGGER.error("Exception while checking BitLocker on %s: %s", drive_letter, exc)
        return {}


def is_drive_bitlocker_allowed(drive_letter: str) -> bool:
    """
    Decide whether the USB drive is allowed.

    We allow only if:
    - BitLocker ProtectionStatus == 1
    - EncryptionPercentage == 100

    This is strict by design.
    """
    info = get_bitlocker_info(drive_letter)
    if not info:
        LOGGER.info("No BitLocker info found for %s. Treating as NOT allowed.", drive_letter)
        return False

    protection_status = info.get("ProtectionStatus")
    encryption_percentage = info.get("EncryptionPercentage")
    volume_status = str(info.get("VolumeStatus", "")).strip()

    LOGGER.info(
        "Drive %s BitLocker info: ProtectionStatus=%s, EncryptionPercentage=%s, VolumeStatus=%s",
        drive_letter,
        protection_status,
        encryption_percentage,
        volume_status,
    )

    if protection_status == 1 and encryption_percentage == 100:
        return True

    return False


def dismount_drive(drive_letter: str) -> bool:
    """
    Block access to the drive by dismounting it.
    Uses: mountvol X: /p

    This requires Administrator rights and works best when the service runs as LocalSystem.
    """
    try:
        result = run_command(["mountvol", drive_letter, "/p"], timeout=20)

        if result.returncode == 0:
            LOGGER.warning("Blocked non-BitLocker USB drive by dismounting %s", drive_letter)
            return True

        LOGGER.error(
            "Failed to dismount %s | code=%s | stdout=%s | stderr=%s",
            drive_letter,
            result.returncode,
            result.stdout.strip(),
            result.stderr.strip(),
        )
        return False

    except Exception as exc:
        LOGGER.error("Exception while dismounting %s: %s", drive_letter, exc)
        return False


def log_event_info(message: str) -> None:
    LOGGER.info(message)
    try:
        servicemanager.LogInfoMsg(message)
    except Exception:
        pass


def log_event_error(message: str) -> None:
    LOGGER.error(message)
    try:
        servicemanager.LogErrorMsg(message)
    except Exception:
        pass


class UsbBitLockerGuardService(win32serviceutil.ServiceFramework):
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = SERVICE_DISPLAY_NAME
    _svc_description_ = SERVICE_DESCRIPTION

    def __init__(self, args):
        super().__init__(args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.running = True
        self.known_removable_drives: Set[str] = set()

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.running = False
        win32event.SetEvent(self.stop_event)
        log_event_info(f"{SERVICE_NAME} stop requested.")

    def SvcDoRun(self):
        log_event_info(f"{SERVICE_NAME} started.")
        try:
            self.main()
        except Exception as exc:
            log_event_error(f"{SERVICE_NAME} crashed: {exc}")
            raise

    def main(self):
        self.known_removable_drives = get_removable_drives()
        log_event_info(f"Initial removable drives: {sorted(self.known_removable_drives)}")

        while self.running:
            current_drives = get_removable_drives()
            new_drives = current_drives - self.known_removable_drives
            removed_drives = self.known_removable_drives - current_drives

            for drive in sorted(new_drives):
                self.handle_new_usb_drive(drive)

            if removed_drives:
                for drive in sorted(removed_drives):
                    LOGGER.info("USB drive removed: %s", drive)

            self.known_removable_drives = current_drives

            wait_result = win32event.WaitForSingleObject(
                self.stop_event,
                POLL_INTERVAL_SECONDS * 1000
            )
            if wait_result == win32event.WAIT_OBJECT_0:
                break

        log_event_info(f"{SERVICE_NAME} stopped.")

    def handle_new_usb_drive(self, drive_letter: str) -> None:
        LOGGER.info("Detected new removable drive: %s", drive_letter)

        # Small delay to let Windows finish mounting
        time.sleep(2)

        allowed = is_drive_bitlocker_allowed(drive_letter)

        if allowed:
            LOGGER.info("Allowed USB drive %s because BitLocker is enabled.", drive_letter)
        else:
            LOGGER.warning(
                "Drive %s is NOT BitLocker protected. Attempting to block access.",
                drive_letter,
            )
            success = dismount_drive(drive_letter)
            if success:
                LOGGER.warning("Access blocked for %s", drive_letter)
            else:
                LOGGER.error("Could not block access for %s", drive_letter)


if __name__ == "__main__":
    # Commands:
    #   python usb_bitlocker_guard_service.py install
    #   python usb_bitlocker_guard_service.py start
    #   python usb_bitlocker_guard_service.py stop
    #   python usb_bitlocker_guard_service.py remove
    #   python usb_bitlocker_guard_service.py debug
    win32serviceutil.HandleCommandLine(UsbBitLockerGuardService)