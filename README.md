## USB BitLocker Guard (Python)

This small Windows utility watches for new **removable USB drives** and only allows them if they are **BitLocker-encrypted**.  
If a new USB drive is detected without BitLocker, it shows a warning and attempts to **eject / unmount** it.

### How it works

- Periodically queries Windows for **removable drives** (DriveType=2) via `wmic logicaldisk`.
- For each **newly connected** drive:
  - Runs `manage-bde -status <DriveLetter>` to check **BitLocker status**.
  - If BitLocker is **ON** and the volume is fully encrypted, the drive is allowed.
  - If not, it calls `mountvol <DriveLetter>:\ /p` (and a fallback) to **unmount** the drive and shows a Windows **message box**.

> ⚠️ **Important:**  
> - This script is intended for **personal security**, not enterprise-grade enforcement.  
> - It should be run from an **elevated (Administrator)** command prompt so that `manage-bde` and `mountvol` can work correctly.

### Requirements

- Windows with BitLocker support.
- Python 3.8+ installed and on the PATH.
- No third-party Python packages are required (only the standard library is used).

### How to run

1. Open **Start** → search for **"cmd"**.
2. Right-click **Command Prompt** → **Run as administrator**.
3. Navigate to this folder, for example:
   ```cmd
   cd /d E:\Task\BitLocker
   ```
4. Run the script:
   ```cmd
   python usb_bitlocker_guard.py
   ```
5. Leave the window open while you work.  
   - When you plug in a new USB drive:
     - If it is BitLocker-encrypted, the script logs that it is allowed.
     - If not, a warning pops up and the drive is ejected/unmounted.

### Notes and limitations

- The detection of BitLocker status parses **English** output from `manage-bde`; it may not work on non-English Windows installations.
- A user with sufficient rights can always **kill the script** or plug in a device before the script starts; this is meant as an **extra safety layer**, not a perfect lock.
- Drives already connected **before** the script starts are only logged once; they are not re-checked until they are unplugged and plugged in again.

