import supervisor
import usb_cdc
import usb_hid
import usb_midi

supervisor.set_usb_identification(manufacturer="Baird", product="Baird BLE Keyboard")
usb_cdc.enable(console=False, data=True)
usb_hid.disable()
usb_midi.disable()
