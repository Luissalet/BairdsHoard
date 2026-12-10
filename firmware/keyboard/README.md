# USB to Bluetooth mouse and keyboard

Each board uses one USB connection to Baird and advertises one Bluetooth LE HID device. **Bluetooth-Mouse B** moves and clicks on the receiving computer's primary screen. **Bluetooth-Keyboard B** uses the Windows Spanish (Spain) layout. Baird identifies the boards by firmware protocol on each connection.

## Set up the board

The Bluetooth link carries standard HID input. Firmware maintenance uses the USB connection. The USB host can identify the bridge and read its firmware volume.

Baird shows a separate Bluetooth switch for each device. Turning one off disconnects its Bluetooth peer and stops advertising. The board keeps its USB control channel, pairing information and switch setting across restarts. Turn the switch on to reconnect. The USB status response includes `enabled`, `connected`, `paired`, `ready` and `advertising`.

## Recovery

The board keeps itself reachable without replugging:

- An unexpected error restarts the program. The error text and a count stay in non-volatile memory and appear in the status as `fault` and `faults`.
- A report that the radio refuses is retried. A link that keeps refusing reports is disconnected so the receiving computer reconnects.
- The board advertises again after every disconnection and restarts an advertisement nobody answers every two minutes. An unpaired peer loses the link after one minute.
- The status also reports `firmware`, `uptime_s`, `links`, `drops`, `reset` (why the board and the program last started).
- With CircuitPython 8.1.0 a running board does not answer when the host enumerates its USB port again, which happens when the host restarts while the board keeps its power. A board whose USB port is down restarts itself after 20 seconds, then after 1, 5, 15 and every 60 minutes, and reports the count as `usb_resets`.
- The board's drive is a second way in. The board restarts when the content of `baird-restart.txt` on its drive changes, so the host can restart a board whose serial port has stopped answering. Baird writes that file by itself when a board's serial port stays blocked, and **Reconectar** falls back to it.
- With two boards on the same host, the serial port of one tends to block when the host opens it while the other board is starting. Baird restarts both boards in one pass and opens no port for 10 seconds after a restart.
- `{"op": "restart"}` restarts the program on request, and `"mode": "reset"` restarts the whole board. Baird offers it as **Reconectar** and as the `input_restart` tool. `{"op": "fault"}` ends the program with an error to exercise the recovery, and `{"op": "forget"}` clears the stored error and its count.

The program leaves the board's hardware watchdog off. With CircuitPython 8.1.0 on this board, a watchdog reset while USB is connected leaves the USB port down until the board loses power.

Each request may carry an `id`. The reply returns it, so an answer always belongs to its request.

1. On a nice!nano board in UF2 mode, read `INFO_UF2.TXT`. This configuration uses Board-ID `nRF52840-nicenano`, S140 6.1.1 and bootloader 0.6.0. Save `CURRENT.UF2` locally before changing the board.
2. Copy the [nice!nano CircuitPython 8.1.0 image](https://downloads.circuitpython.org/bin/nice_nano/en_US/adafruit-circuitpython-nice_nano-en_US-8.1.0.uf2) to the bootloader drive. It remounts as `CIRCUITPY`.
3. Install the Python sources in `CIRCUITPY/lib`. Use the `adafruit_ble` directory from [Adafruit BLE 10.0.9](https://pypi.org/project/adafruit-circuitpython-ble/10.0.9/), the `adafruit_hid` directory from [Adafruit HID 6.0.1](https://pypi.org/project/adafruit-circuitpython-hid/6.0.1/), and [keyboard_layout_win_es.py](https://raw.githubusercontent.com/Neradoc/Circuitpython_Keyboard_Layouts/6b4cf4fd8ce761dc71b8a8ae219976a9a3510600/libraries/layouts/keyboard_layout_win_es.py). Copy the .py files and their directories. Host bytecode caches are unnecessary.
4. Set `BAIRD_HID_ROLE = "mouse"` or `BAIRD_HID_ROLE = "keyboard"` in `CIRCUITPY/settings.toml`. Copy `boot.py` and `code.py` from this directory to the root of the volume. Eject it, unplug and reconnect the board. Files copied to the volume take effect on the next restart. When changing a previously paired board's role, remove its old pairing on the receiving computer and pair it again.
5. On the Baird PC, install the application's `requirements.txt` (or install `pyserial>=3.5,<4` into an existing installation). Open **Ratón y teclado Bluetooth** in the toolbar and pair the devices in the receiving computer's Bluetooth settings. Click **Comprobar conexión**. Choose a point on the HDMI picture or enter coordinates as percentages, then click **Mover puntero** or **Hacer clic**. For typing, focus a text field on the receiver, enter the text in Baird and click **Enviar texto**.

For shortcuts, write one such as `ctrl+enter` under **Atajo para el equipo de destino** and click **Enviar atajo**. The keyboard board takes `{"op": "keys", "combos": [["CONTROL", "ENTER"]]}`: each combination lists `adafruit_hid` key names or single characters of the layout, is held for `hold_ms` (40 by default) and released, with `gap_ms` (60) between combinations, up to 40 per request. The reply counts them in `pressed`.

The panel sends up to 240 characters per line. Use the same input language on the receiving computer and turn Caps Lock off for mixed-case text. The status reports an active paired Bluetooth connection. The send response counts characters passed to the keyboard service. The receiving application determines where they appear.
