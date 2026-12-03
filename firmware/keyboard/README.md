# USB to Bluetooth keyboard

The USB connection carries text from Baird. The receiving computer pairs with **Bluetooth-Mouse B**, a Bluetooth LE HID keyboard. Select the Windows Spanish (Spain) keyboard layout on that computer.

## Set up the board

1. On a nice!nano board in UF2 mode, read `INFO_UF2.TXT`. This configuration uses Board-ID `nRF52840-nicenano`, S140 6.1.1 and bootloader 0.6.0. Save `CURRENT.UF2` locally before changing the board.
2. Copy the [nice!nano CircuitPython 8.1.0 image](https://downloads.circuitpython.org/bin/nice_nano/en_US/adafruit-circuitpython-nice_nano-en_US-8.1.0.uf2) to the bootloader drive. It remounts as `CIRCUITPY`.
3. Install the Python sources in `CIRCUITPY/lib`. Use the `adafruit_ble` directory from [Adafruit BLE 10.0.9](https://pypi.org/project/adafruit-circuitpython-ble/10.0.9/), the `adafruit_hid` directory from [Adafruit HID 6.0.1](https://pypi.org/project/adafruit-circuitpython-hid/6.0.1/), and [keyboard_layout_win_es.py](https://raw.githubusercontent.com/Neradoc/Circuitpython_Keyboard_Layouts/6b4cf4fd8ce761dc71b8a8ae219976a9a3510600/libraries/layouts/keyboard_layout_win_es.py). Copy the .py files and their directories. Host bytecode caches are unnecessary.
4. Copy `boot.py` and `code.py` from this directory to the root of `CIRCUITPY`. Eject the volume, unplug the board and reconnect it. It advertises a keyboard and exposes a USB serial data port.
5. On the Baird PC, install the application's `requirements.txt` (or install `pyserial>=3.5,<4` into an existing installation). Open **Teclado Bluetooth** in the toolbar. On the receiving computer, add the keyboard in Bluetooth settings, then focus a text field. Click **Comprobar conexión** and **Enviar texto** in Baird.

The panel sends up to 240 characters per line. Use the same input language on the receiving computer and turn Caps Lock off for mixed-case text. The status reports an active paired Bluetooth connection. The send response counts characters passed to the keyboard service. The receiving application determines where they appear.
