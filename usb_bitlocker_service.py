import os
import sys
import time
import logging
import subprocess
import servicemanager
import win32event
import win32service
import win32serviceutil

from typing import Set, List


CREATE_NO_WINDOW = 0x08000000
LOG_FILE = r"C:\ProgramData\UsbBitLockerGuard\service.log"


def ensure_log_dir():
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)


def setup_logging():
    ensure_log_dir()
    logging.basicConfig(
        filename=LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )


def check_output_hidden(args):
    result = subprocess.run(
        args,
        text=True,
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, args, output=result.stdout, stderr=result.stderr
        )
    return result.stdout


def run_hidden_command(args):
    return subprocess.run(
        args,
        text=True,
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
    )


def get_removable_drives() -> List[str]:
    try:
        output = check_output_hidden(
            ["wmic", "logicaldisk", "where", "drivetype=2", "get", "deviceid"]
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        logging.exception("Failed to get removable drives.")
        return []

    drives: List[str] = []
    for line in output.splitlines():
        line = line.strip()
        if len(line) == 2 and line[1] == ":" and line[0].isalpha():
            drives.append(line)
    return drives


def is_bitlocker_encrypted(drive: str) -> bool:
    try:
        output = check_output_hidden(["manage-bde", "-status", drive])
    except (subprocess.CalledProcessError, FileNotFoundError):
        logging.warning("Could not check BitLocker status for %s", drive)
        return False

    encrypted = False
    protection_on = False

    for raw_line in output.splitlines():
        line = raw_line.strip()

        if line.startswith("Conversion Status"):
            if "Fully Encrypted" in line or "Used Space Only Encrypted" in line:
                encrypted = True

        if line.startswith("Protection Status"):
            if "Protection On" in line:
                protection_on = True

    return encrypted and protection_on


def block_unencrypted_drive(drive: str) -> None:
    logging.warning("USB drive %s is NOT BitLocker-encrypted. Blocking it.", drive)

    try:
        result = run_hidden_command(["mountvol", f"{drive}\\", "/p"])
        if result.returncode == 0:
            logging.info("Successfully unmounted %s with mountvol /p", drive)
            return
        else:
            logging.warning("mountvol /p failed for %s: %s", drive, result.stderr)
    except Exception:
        logging.exception("Error running mountvol /p for %s", drive)

    try:
        result = run_hidden_command(["mountvol", f"{drive}\\", "/d"])
        if result.returncode == 0:
            logging.info("Removed mount point for %s with mountvol /d", drive)
            return
        else:
            logging.warning("mountvol /d failed for %s: %s", drive, result.stderr)
    except Exception:
        logging.exception("Error running mountvol /d for %s", drive)

    logging.error("Could not block drive %s", drive)


def handle_new_drive(drive: str) -> None:
    logging.info("New USB drive detected: %s", drive)

    if is_bitlocker_encrypted(drive):
        logging.info("%s is BitLocker-encrypted. Access allowed.", drive)
    else:
        block_unencrypted_drive(drive)


class UsbBitLockerGuardService(win32serviceutil.ServiceFramework):
    _svc_name_ = "UsbBitLockerGuard"
    _svc_display_name_ = "USB BitLocker Guard"
    _svc_description_ = "Allows only BitLocker-protected removable USB drives."

    def __init__(self, args):
        super().__init__(args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.running = True

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.running = False
        win32event.SetEvent(self.stop_event)
        logging.info("Service stop requested.")

    def SvcDoRun(self):
        setup_logging()
        logging.info("Service started.")
        servicemanager.LogInfoMsg("USB BitLocker Guard service started.")

        try:
            self.main()
        except Exception:
            logging.exception("Service crashed.")
            raise

    def main(self):
        known_drives: Set[str] = set(get_removable_drives())
        if known_drives:
            logging.info(
                "Connected removable drives at startup: %s",
                ", ".join(sorted(known_drives))
            )

        while self.running:
            wait_result = win32event.WaitForSingleObject(self.stop_event, 3000)
            if wait_result == win32event.WAIT_OBJECT_0:
                break

            try:
                current_drives = set(get_removable_drives())
                new_drives = current_drives - known_drives

                for drive in sorted(new_drives):
                    handle_new_drive(drive)

                known_drives = current_drives

            except Exception:
                logging.exception("Error in monitoring loop.")

        logging.info("Service stopped.")


if __name__ == "__main__":
    win32serviceutil.HandleCommandLine(UsbBitLockerGuardService)