import subprocess
import time
import ctypes
from typing import Set, List


MB_ICONWARNING = 0x30
MB_OK = 0x0


def show_message_box(text: str, title: str) -> None:
    """Show a simple Windows message box (Unicode)."""
    ctypes.windll.user32.MessageBoxW(None, text, title, MB_ICONWARNING | MB_OK)


def get_removable_drives() -> List[str]:
    """
    Return a list of drive letters (like 'E:') for removable drives (DriveType=2).
    Uses WMIC, which is built into Windows.
    """
    try:
        output = subprocess.check_output(
            ["wmic", "logicaldisk", "where", "drivetype=2", "get", "deviceid"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []

    drives: List[str] = []
    for line in output.splitlines():
        line = line.strip()
        # Typical lines look like: "E:" or "F:"
        if len(line) == 2 and line[1] == ":" and line[0].isalpha():
            drives.append(line)
    return drives


def is_bitlocker_encrypted(drive: str) -> bool:
    """
    Check if the given drive (like 'E:') is BitLocker-encrypted.
    Uses 'manage-bde -status'.
    NOTE: Output parsing is based on English text and may not work
    on non-English Windows installations.
    """
    try:
        output = subprocess.check_output(
            ["manage-bde", "-status", drive],
            text=True,
            stderr=subprocess.STDOUT,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        # If manage-bde is not available or errors, assume NOT encrypted.
        return False

    encrypted = False
    protection_on = False

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if line.startswith("Conversion Status"):
            # Example: "Conversion Status:    Fully Encrypted"
            if "Fully Encrypted" in line or "Used Space Only Encrypted" in line:
                encrypted = True
        if line.startswith("Protection Status"):
            # Example: "Protection Status:    Protection On"
            if "Protection On" in line:
                protection_on = True

    # For personal security, require that BitLocker is enabled and protection is on.
    return encrypted and protection_on


def block_unencrypted_drive(drive: str) -> None:
    """
    Attempt to block usage of an unencrypted USB drive by removing its mount.
    Uses 'mountvol <drive> /p' which requires Administrator privileges.
    """
    message = (
        f"USB drive {drive} is NOT BitLocker-encrypted.\n\n"
        "For your security, it will be ejected / unmounted."
    )
    print(message)
    # Show a warning pop-up
    try:
        show_message_box(message, "USB Blocked")
    except Exception:
        # If message box fails for some reason, just continue.
        pass

    # Try to unmount / remove the volume
    try:
        # '/p' removes the volume mount point and makes the volume offline.
        # This usually requires an elevated (Administrator) command prompt.
        subprocess.run(
            ["mountvol", f"{drive}\\", "/p"],
            check=True,
            text=True,
            capture_output=True,
        )
        print(f"[INFO] Successfully unmounted {drive}")
    except subprocess.CalledProcessError as exc:
        print(f"[WARN] Failed to unmount {drive} with 'mountvol /p': {exc}")
        # Fallback: try to remove the mount point only
        try:
            subprocess.run(
                ["mountvol", f"{drive}\\" , "/d"],
                check=True,
                text=True,
                capture_output=True,
            )
            print(f"[INFO] Removed mount point for {drive}")
        except subprocess.CalledProcessError as exc2:
            print(f"[ERROR] Could not block drive {drive}: {exc2}")


def handle_new_drive(drive: str) -> None:
    """Check a newly detected USB drive and block it if not BitLocker-encrypted."""
    print(f"[INFO] New USB drive detected: {drive}")
    if is_bitlocker_encrypted(drive):
        print(f"[OK] {drive} is BitLocker-encrypted. Access allowed.")
    else:
        print(f"[BLOCK] {drive} is NOT BitLocker-encrypted.")
        block_unencrypted_drive(drive)


def monitor_usb_drives(poll_interval_seconds: int = 3) -> None:
    """
    Main loop: periodically check for new removable drives and enforce BitLocker.
    """
    print("Starting USB BitLocker guard.")
    print("This script should be run as Administrator for full protection.")
    print("Press Ctrl+C to stop.\n")

    known_drives: Set[str] = set(get_removable_drives())
    if known_drives:
        print(f"[INFO] Currently connected removable drives at startup: {', '.join(sorted(known_drives))}")
        print("These will NOT be re-checked automatically until reinserted.\n")

    try:
        while True:
            current_drives = set(get_removable_drives())
            # New drives are ones that appear in current but not in known
            new_drives = current_drives - known_drives

            for drive in sorted(new_drives):
                handle_new_drive(drive)

            # Update known drives set
            known_drives = current_drives
            time.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        print("\nStopping USB BitLocker guard.")


if __name__ == "__main__":
    monitor_usb_drives()

