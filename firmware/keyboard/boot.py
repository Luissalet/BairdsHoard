import os
import supervisor
import usb_cdc
import usb_hid
import usb_midi

role = "Mouse" if os.getenv("BAIRD_HID_ROLE") == "mouse" else "Keyboard"
supervisor.set_usb_identification(manufacturer="Baird", product="Baird BLE " + role)
usb_cdc.enable(console=False, data=True)
usb_hid.disable()
usb_midi.disable()
