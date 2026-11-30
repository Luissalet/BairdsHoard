# Capture source bar

The capture card needs no confirmation: the **Capture card enabled** switch in Settings turns it on and off, and Baird opens the device only while somebody is looking (a viewer, a recording or an assistant). When an assistant asks for the live picture and the card is switched off, Baird switches it on for that call.

In local Settings, enable **Displays on this PC** to add **Other display** and **Physical overlay** to add **Overlay**. Confirm each switch with its Windows shortcut. To capture a display, choose it, open **Confirm in settings**, and confirm the separate capture switch. The same switch stops capture. The profile keeps feature choices and the selected source. Local capture authorization is reset when the mode, display or running instance changes. Baird shows text while viewing, recording or blocked by privacy. The source controls follow the browser's language or the workspace's explicit language.

The app checks the family's screen privacy settings before opening a local producer and rechecks during capture. With a scoped authority, status also checks an armed display while idle. Private mode, an excluded application on the selected display, an unconfirmed policy or a missing display stops local capture. Baird drops the incoming bytes before they reach the capture buffer and clears the live view. If recording, it keeps the portion already captured. When the authority allows capture again, the selected display stays off until you confirm the capture shortcut in Settings. The Displays switch can stay on.

Next to **Displays on this PC**, Settings shows the choice saved in Talos and explains any privacy block. **Choose privacy** offers explicit private and not-private choices. Talos saves the choice even with its Screen module off. This does not enable the module or arm capture. The local Talos API defaults to `127.0.0.1:5220`. An isolated test can point `BAIRD_TALOS_URL` at its own loopback port.

## Agent tools

- **source_list** reports the selected mode, screen activation, feature states and available display identities.
- **source_select** chooses a mode and an optional display from **source_list**. It gives back an undo token when the selection changes.
- **source_undo** restores that previous selection while the token is current. A restored local source starts off.

The person turns on local viewing in Baird. Existing picture and recording tools work on the selected source once it is available.

## Connecting the screen producers and the Hub

Pass a **ScreenBackend** and a **read_screen_policy** callback when creating **Services**. The backend lists **Display** descriptors, builds a **CaptureSource** from the chosen descriptor, and reports the identities of applications visible on the chosen display. Supply a layout fingerprint alongside the display ID so a replaced or repositioned display requires reselection. The visibility callback returns **None** when it cannot confirm the apps. A policy with configured exclusions then blocks capture.

The Hub callback returns a **ScreenPolicy** with a private-mode flag and excluded application identities. A failed query blocks capture. Baird requests current policy before every transport read, before accepting its result and before each consumer receives a block. The supervisor also checks while the stream is silent. On-demand pictures and clips stay in a temporary directory off the library's file routes. Baird publishes completed files with a rename after the final privacy check and discards pending files when the source is revoked. The Hub adapter supplies **subscribe_screen_policy(display_id, on_revoke)** through Services for push revocation. It calls **on_revoke** synchronously for the selected display when its permission changes to private, excluded, or unknown, before acknowledging the privacy change. An unknown state or lost subscription uses **None**. The subscription returns an unsubscribe callback. Baird latches the block immediately, closes the affected local producer and clears the buffer. Transport reads and consumer calls share a session gate. Baird confirms the revocation after admitted work has left the gate. If a read or delivery fails to drain, the callback raises a timeout and capture stays off. The person must start viewing again. For physical capture, the producer's acquisition guard requires a lease for each hardware read. The Windows parent uses the same scope and authoritative revision for activation, consumer delivery and final publication. The production Hub adapter must coordinate leases across processes. The Hub receives metadata queries. The local producer supplies media directly to Baird.

Use the same producer for Other display and Overlay. The overlay integration consumes the selected mode and display identity to decide where to draw guidance. The capture path goes through **SourceControls** for both modes. Without a backend, the source bar shows no displays. Supply a synthetic producer and a policy double for isolated instances.

## Castellano

La capturadora no pide confirmación: el interruptor **Capturadora activada** de Ajustes la enciende y la apaga, y Baird abre el dispositivo solo mientras alguien mira (un visor, una grabación o un asistente). Si un asistente pide la imagen en directo con la capturadora apagada, Baird la enciende para esa llamada.

En Ajustes desde este PC, activa **Pantallas de este PC** para añadir **Otra pantalla** y **Overlay físico** para añadir **Overlay**. Confirma cada interruptor con su atajo de Windows. Para capturar una pantalla, elígela, pulsa **Confirmar en ajustes** y confirma el interruptor de captura. El mismo interruptor detiene la captura. El perfil conserva los ajustes de las funciones y la fuente seleccionada. El permiso de captura local termina al cambiar de modo o pantalla y al cerrar Baird.

Si se activa el modo privado, aparece una aplicación excluida, la pantalla cambia o Baird no puede comprobar la política, el visor local se apaga y se vacía la imagen en memoria, aunque la fuente haya dejado de enviar datos. Las capturas y los clips se preparan fuera del listado y de las descargas. Baird publica el archivo completo después de la última comprobación de privacidad y descarta los guardados en curso cuando se corta la fuente. Una grabación conserva el tramo anterior al corte. Baird consulta la política vigente antes de cada lectura del transporte y antes de entregar los datos a cada consumidor. Un aviso del Hub bloquea la fuente, detiene el productor y vacía el búfer de inmediato. Las lecturas y las entregas a consumidores comparten el bloqueo de la sesión. Baird espera a que terminen las lecturas y entregas autorizadas antes de confirmar el corte. Si la política se desconoce, la fuente queda apagada. Después de resolver la causa, vuelve a confirmar la captura.

Junto a **Pantallas de este PC**, Ajustes muestra la elección guardada en Talos y explica el bloqueo de privacidad. En **Elegir privacidad** puedes guardar el estado privado o no privado aunque Pantalla esté apagada en Talos. El módulo conserva su estado de encendido y la autorización de captura se confirma por separado. La API local de Talos usa `127.0.0.1:5220` por defecto. Una prueba aislada puede usar su propio puerto local con `BAIRD_TALOS_URL`.

Los agentes pueden listar las fuentes con **source_list**, elegirlas con **source_select** y volver a la selección anterior con **source_undo**. La activación de la pantalla local se hace desde Baird.

Si la pantalla está armada y en reposo, el estado también consulta la política vigente. En cuanto Talos vuelve a permitir la captura, la pantalla seleccionada sigue apagada hasta que confirmes el atajo de captura en Ajustes. Puedes mantener encendido el interruptor de Pantallas.
