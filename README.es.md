# Baird's Hoard

[English](README.md)

Ver en directo, capturar, guardar los últimos segundos y grabar otro ordenador conectado a este PC por una capturadora HDMI; los archivos se arrastran o se pegan directamente en un chat, y un puente MCP deja que los asistentes también vean esa pantalla.

Forma parte de la familia Hoard (Hoard Hub, Faustus). Funciona en local en Windows, puerto **5232**.

## Qué es

Baird's Hoard convierte una capturadora HDMI en una herramienta para trabajar con la pantalla de otro ordenador: la ves en directo, mejoras la imagen con una GPU libre si quieres, haces capturas, guardas los últimos segundos, grabas, anotas, buscas el texto de las pantallas capturadas y vigilas cambios. Cada archivo queda listo para arrastrarlo a un chat, y los asistentes tienen las mismas capacidades por MCP. En modo copilot un asistente te guía en directo sobre esa pantalla: marca encima de la imagen dónde pulsar y qué escribir, te dice debajo qué hacer y avanza solo según lo vas haciendo.

## Qué hace

| | |
|---|---|
| **Ratón y teclado Bluetooth** | Empareja **Bluetooth-Mouse B** como ratón y **Bluetooth-Keyboard B** como teclado español. Cada uno usa su propia placa USB. En la pantalla principal y en el panel puedes ver su conexión y activar o desactivar el Bluetooth de cada placa. La entrada del copiloto en `/copilot` explica cómo usarlas. Desde la barra superior puedes elegir un punto de la imagen HDMI para mover el puntero o hacer clic, enviar una línea de texto o enviar un atajo escrito como `ctrl+enter`. En **Enseñar puntos**, marca los destinos por orden. En **Macros de teclado y ratón**, intercala movimientos, clics y texto de hasta 240 caracteres imprimibles por paso. Puedes subir un paso en la lista y fijar su espera previa. Baird controla los tiempos y envía cada acción a la placa correspondiente. Guarda la secuencia con un nombre, elige los segundos entre vueltas y pulsa **Probar una vuelta** o **Repetir**. Puedes cerrar la pestaña y volver al panel para pulsar **Detener**. Una placa que sufre un error de radio reinicia su programa y vuelve a conectarse sola, y una escritura espera unos segundos a un enlace que acaba de caerse. El panel muestra el firmware de cada placa, el tiempo que lleva encendida, los cortes de Bluetooth y su último error, y **Reconectar**, junto a los interruptores, reinicia las dos sin tocar los cables. Una placa que pierde el USB sin perder la corriente (por ejemplo, al reiniciarse el PC) se reinicia sola en 20 segundos y vuelve a conectarse. Una placa cuyo puerto serie deja de contestar a Windows no frena a la otra: Baird muestra **USB bloqueado** y la reinicia a través de su unidad en unos segundos, y **Reconectar** lo vuelve a pedir por la misma vía. Una placa con corriente que Windows no identifica también muestra **USB bloqueado** y solo hay que reenchufarla si no vuelve sola. Cada cambio de estado de una placa queda en el registro. MCP ofrece `input_status` para consultar ambas placas, `input_restart`, `mouse_status`, `mouse_move`, `mouse_click` y `keyboard_status`. En una sesión HDMI activa, el copiloto puede enfocar un campo y escribir una línea con `copilot_type_text`, y pulsar atajos y otras teclas con `copilot_press_keys` (`ctrl+enter`, `alt+tab`, una secuencia como `ctrl+k ctrl+s` o `down` con `times=5`). Añade `preview_region` con el rectángulo del campo en la imagen HDMI completa para recibir el borrador en la misma respuesta. [Firmware y preparación](firmware/keyboard/README.md). |
| **Directo** | La pantalla del otro ordenador en una ventana, 1080p con sonido y menos de un segundo de retardo. Se copia el H.264/AAC que ya codifica la capturadora a MP4 fragmentado y lo reproduce el decodificador por hardware del navegador: sin recodificar, casi sin CPU. |
| **Mejorar** | Cadena opcional en la GPU entre la señal y lo que ves y guardas, con un interruptor por efecto: reducción de ruido, superresolución (×1,5, ×2, ×3), nitidez, más fotogramas (mezcla para el directo, con movimiento compensado para vídeos guardados) y HDR10 para vídeos guardados. Los clips y las grabaciones salen de la imagen mejorada mientras está activa; las capturas y `screen_look` siguen siendo el original. Los efectos usan Vulkan (libplacebo, `nlmeans_vulkan`) y NVENC en la GPU que elijas, con alternativas por CPU; **Medir coste** dice cuántos milisegundos suma cada efecto por fotograma y si la cadena aguanta en tiempo real. Un vídeo guardado tiene su copia mejorada «(mejorado)» desde su tarjeta. |
| **Captura** (`C`) | El fotograma actual exacto en PNG (o JPG), guardado en una décima de segundo. |
| **Últimos segundos** (`B`) | Los últimos 30 s (configurable, hasta la ventana de memoria) en MP4 al instante: la app guarda el pasado reciente en memoria, cortado en fotogramas clave. |
| **Repasar** (`Mayús+B`) | Guarda los últimos segundos y abre el clip sin interrumpir el directo. También puedes repasar un vídeo de Recientes y saltar a sus coincidencias de búsqueda. Marca instantes a mano o elige inicio, mitad y final. Las miniaturas permiten volver a cada punto o quitarlo. **Preparar borrador** abre tu pregunta en Faustus con las imágenes elegidas y sus tiempos. |
| **Transcribir** | Graba el documento al pasar por él o pulsa **Transcribir grabación** en un MP4 de Recientes. Windows OCR guarda texto e imágenes durante la captura. Con UnlimitedOCR local, la lectura automática distingue código, documentos y esquemas. Cuando se ven la ruta y los números del editor, el informe reúne las líneas por archivo, señala huecos y enlaza los tramos con sus fotogramas. Puedes descargar el TXT de cada archivo o el ZIP con el índice de tiempos. **Revisar texto** permite cotejar y corregir cada vista. Durante la captura, Baird avisa si saltas líneas numeradas, si el texto pierde legibilidad o si avanzas sin solape. Al retroceder, actualiza las líneas pendientes. |
| **Grabar** (`R`) | Elige **Vídeo con sonido**, **Solo cambios de pantalla** o una imagen cada 1, 2, 5 o 10 segundos. En **Solo cambios de pantalla** Baird guarda un fotograma solo cuando la imagen cambia: cada pantalla distinta queda una vez y los tramos quietos (una página fija, el bloqueo de Windows) se colapsan a un fotograma, sin depender del ritmo de la fuente; ideal para revisar un documento o un lector como Gargantua sin que tengan que cuadrar los tiempos. El modo por intervalos guarda una imagen cada N segundos. Ambos dan un MP4 sin audio (AV1 con SVT-AV1 disponible, H.264 en el resto) a la resolución de la señal, y permiten pausar, reanudar y abrir el resultado en la biblioteca. |
| **Recientes** | Cada archivo aparece al momento en la lista lateral: arrastra la tarjeta a un chat, un correo o una carpeta (en la ventana Hoard es un arrastre de archivo real), o pulsa **Copiar** y pega con Ctrl+V. **Explorador** lo muestra, **Ligera** hace una copia 720p para chats con límite de tamaño y **Borrar** lo manda a la papelera. Los archivos borrados fuera de Baird se quitan del índice de medios al actualizar la lista. |
| **Zona** (`Z`) | Arrastra un rectángulo sobre el directo y guarda solo esa zona. Los asistentes pasan `region`. |
| **Anotar** | Flechas, recuadros y texto sobre una captura; se guarda como archivo nuevo «(anotada)» y el original no se toca. Se puede mandar directo a Faustus. |
| **Enviar a Faustus** | El botón **Faustus** adjunta el archivo completo a un chat nuevo. En los resultados de búsqueda de un vídeo, **Enviar fotograma** adjunta solo la imagen de ese instante. El borrador incluye el nombre del vídeo y el segundo elegido. |
| **Buscar por texto** | Busca en capturas, transcripciones y texto visible de las grabaciones. La primera búsqueda indexa los informes y activa el OCR de Windows para los vídeos de la biblioteca. El índice se actualiza en segundo plano. Cada resultado incluye el fragmento y los segundos donde aparece. Pulsa un tiempo para abrir el vídeo o, si falta la grabación, su vista en el informe. |
| **Vigilar** | Reglas que avisan cuando una zona cambia (o se queda quieta) o cuando aparece o desaparece un texto; el aviso guarda una captura, emite `baird.watch` en el bus de la familia y notifica por el Hub. |
| **Vista mini** (`P`) | Ventana picture-in-picture siempre encima para vigilar el otro ordenador. |
| **Copilot** | Un asistente te guía en directo mientras sigues trabajando en el otro ordenador. Dibuja encima del directo: un punto rojo donde pulsar, recuadros, flechas para arrastrar, el texto que escribir junto a su campo, las teclas que pulsar. La instrucción de cada paso va de subtítulo debajo de la imagen (dentro de ella en pantalla completa), y al lado hay una conversación donde el asistente te habla y tú le contestas; un interruptor lo lee todo en voz alta. Baird pasa al paso siguiente solo: mira la imagen y lee su texto (el OCR que trae Windows, en este PC), así que al asistente solo se le llama cuando acaba un plan o pulsas **Ayuda**. Una marca puede nombrar el texto al que apunta (`"click": "Guardar"`): Baird lo encuentra, lo sigue si la página se desplaza y lo muestra en cuanto está en pantalla, de modo que se puede mandar un plan entero de una vez. Para seguir un control sin texto, el asistente puede enviar en un paso de `copilot_show` la marca `"marks":[{"box":[40,80,120,40],"track":"<id de copilot_look>"}]`. La marca se oculta si hay varias coincidencias o el control desaparece, y vuelve al distinguirlo. Pulsa **Hecho** para avanzar. El botón **Copilot** de la barra superior copia la dirección que se le pasa a cualquier chat, `http://127.0.0.1:5232/copilot`: ahí el asistente lee cómo se usa y empieza. Un asistente que solo puede abrir páginas lo maneja igual con direcciones (`/copilot/show?plan=…`, `/copilot/wait`, `/copilot/stop`). |
| **Atajos globales** | Ctrl+Alt+C (captura) y Ctrl+Alt+X (últimos segundos) aunque Baird no tenga el foco; se cambian en Ajustes. Un pequeño ayudante los registra en Windows y termina con la app. |
| **Asistentes** | Herramientas MCP (lista vigente en `GET /api/agent/tools`). `screen_look` devuelve la imagen actual para que el asistente vea el otro ordenador; `copilot_show`, `copilot_wait`, `copilot_look` y `copilot_find` guían a la persona en directo; también clip, grabación, biblioteca, copia al portapapeles, `enhance_set`, `enhance_status`, `enhance_benchmark`, `media_enhance`… |

Otras teclas: `M` sonido, `F` pantalla completa (o doble clic en la imagen). Mientras guía un copilot: `Espacio` (o `Intro`, `→`) paso hecho, `←` atrás, `H` ayuda.

Si el driver de la capturadora deja de responder (puede pasar cuando el otro ordenador entra en reposo), el estado dice **La capturadora no responde**: desenchufa su USB, espera cinco segundos y vuelve a enchufarlo; Baird reintenta mientras haya demanda de captura.

### Comparar, retomar y guardar una guía

1. Pulsa **Fijar vista**, trabaja en el otro dispositivo y pulsa **Comparar**. El naranja marca hasta doce zonas de cambio. **Leer cambios de texto** muestra las líneas que han aparecido o desaparecido. Si escribes una línea completa, el OCR local comprueba si estaba antes y si sigue visible. Comprueba el resultado en la imagen, ya que el OCR puede equivocarse.
2. Usa **Comparar de nuevo** para conservar la referencia o **Olvidar vista** para soltarla. Baird comparte una referencia temporal entre las pestañas y el asistente. Se pierde al parar la guía, desactivar el copiloto, perder la señal o cambiar de fuente.
3. Pulsa el contador de pasos de la guía en directo para elegir uno. Los pasos omitidos quedan pendientes. Al final de la lista, **Retomar** te lleva al primero de ellos.
4. En **Repasar**, marca instantes y escribe una nota debajo de cada imagen. **Guardar guía** crea un HTML en Recientes con hasta 60 imágenes, notas y enlaces al vídeo. Puedes imprimirlo o abrirlo sin conexión. Para que funcionen los saltos, conserva el vídeo junto al HTML con su nombre original. Busca una nota en Recientes para encontrar el instante. **Preparar borrador** incluye las notas con sus tiempos y la pregunta en Faustus.

### Consultar la pantalla con poca latencia

Para leer código, en **Ratón y teclado Bluetooth** selecciona un punto de la imagen HDMI y abre **Detalle a tamaño real → Ver detalle**. Activa la actualización tras cada entrada para comprobar el resultado con el copiloto activo. La vista se desplaza sin reducir las letras.

Por MCP, `copilot_inspect` con `{"region":{"x":121,"y":103,"w":545,"h":237},"text":true}` devuelve el recorte del fotograma decodificado en PNG sin reescalado. Las coordenadas se miden sobre la entrada completa. El OCR opcional usa el mismo recorte y da posiciones relativas a él. Comprueba los signos en la imagen. Si pasas la firma `pixels` en `if_pixels`, solo se omite el PNG cuando coinciden la zona y todos sus píxeles.

En una sesión HDMI activa, `copilot_act` o la ruta local `POST /api/keyboard/act` admiten hasta ocho acciones previsibles y devuelven un PNG posterior. Con el cursor en el editor, este ejemplo selecciona desde el inicio hasta el final de la línea.

```json
{"actions":[{"action":"keys","keys":"home"},{"action":"keys","keys":"shift+end"}],"region":{"x":100,"y":80,"w":900,"h":420}}
```

Usa `move` o `click` con `x,y` entre 0 y 1 del escritorio, `keys` para atajos y `text` para una línea. `require_pixels` comprueba la firma de la misma zona antes del primer envío. `wait_ms=0` captura el siguiente fotograma. Por defecto busca cambios durante 800 ms. `completed` cuenta confirmaciones de las placas y `ack_ms` indica sus tiempos acumulados. Comprueba la imagen al cambiar de foco y antes de acciones con consecuencias. Si aparece `interrupted` o `unconfirmed`, vuelve a mirar antes de continuar. No repitas la secuencia automáticamente.

Para buscar en Chrome con Windows en el otro equipo, activa el copiloto con HDMI y comprueba que Chrome está en primer plano. En **Ratón y teclado Bluetooth → Buscar en el equipo HDMI**, elige **Dejar escrito** o **Escribir y buscar**. Cada acción abre una pestaña nueva. Si conoces la posición de Chrome en la barra de tareas puedes indicar el número del 1 al 9 para abrir otra ventana. No adivines la posición.

La herramienta MCP `copilot_browser_search` y la ruta local `POST /api/keyboard/search` aceptan `{"query":"capital de italia","submit":true}`. Sin `submit` queda un borrador. Baird intenta maximizar la ventana y comprueba la barra vacía y el título de la pestaña en inglés o español. Solo pulsa Intro si el OCR de la barra coincide con la consulta completa. Usa hasta 80 caracteres de letras y números separados por espacios. El diseño del navegador, el foco y el OCR pueden cambiar. Si una comprobación falla, revisa la pantalla antes de repetir. La respuesta incluye el estado, los tiempos acumulados en milisegundos y la última imagen cuando sigue disponible.

Conserva una sesión MCP abierta. Para ver la pantalla sin guardar archivos usa `copilot_look` o `screen_look(save=false)`. Con `text=true`, el copiloto aprovecha la misma imagen original para leer las etiquetas por OCR. Solo reutiliza una lectura si coinciden los píxeles completos, el tamaño, el idioma y la escala. Al parar la guía o perder la fuente se borra esa lectura.

Al repetir `copilot_look`, pasa el último `look` como `if_changed_since`. Si coinciden exactamente el encuadre, el tamaño y el JPEG, recibes `same_image=true` y un nuevo identificador sin repetir la imagen. Si falta la referencia o cambia el JPEG, recibes la imagen completa. En `GET /copilot/look.jpg?if_changed_since=ID` la respuesta equivalente es HTTP 204 con el nuevo `X-Copilot-Look`. La compresión de vídeo puede generar diferencias pequeñas incluso en una pantalla quieta.

PyAV decodifica el vídeo en memoria y OpenCV prepara las vistas. Baird conserva la vía de FFmpeg para formatos incompatibles. Las capturas guardadas mantienen el original y las grabaciones conservan su propio flujo.

## Dispositivo

AVerMedia Live Gamer Portable Lite (GL310, USB `07CA:C835`); la Live Gamer Portable (C875) va por el mismo camino. Solo hace falta el driver: `AVer835_x64.inf` (v3.7.64.39, firmado WHQL) del paquete `GL310_3.7.x.39.zip` de AVerMedia. No se usa ninguna aplicación del fabricante. [docs/DEVICE.md](docs/DEVICE.md) explica cómo funciona la captura y por qué los programas de captura habituales no pueden abrir este dispositivo.

## Cómo ejecutarlo

Desde Hoard Hub, con la ficha de Baird's Hoard (arrancar, parar, abrir en una ventana o en una pestaña del navegador).

A mano:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m baird_hoard
```

Necesita ffmpeg en el PATH (o `BAIRD_FFMPEG`). El ayudante nativo `native/bairdcap.exe` se compila la primera vez con el compilador de C# que trae Windows (.NET Framework 4.8).

Los archivos van a `Vídeos\Baird` por defecto (Ajustes → Carpeta). Los ajustes, miniaturas y registros están en `data/`.

La captura se abre bajo demanda: un directo visible, una grabación, una regla de vigilancia activa o una herramienta de imagen pueden abrir la capturadora, y se libera tras 10 segundos sin demanda. Tras perder la señal, el directo ofrece **Reintentar ahora**; cuando el límite horario pausa los reintentos automáticos, **Apertura extra** abre la capturadora una vez más. Un ordenador cuya salida HDMI va protegida (HDCP) se ve en el monitor conectado a la salida de la capturadora, pero no se puede capturar. El Hub omite Baird al arrancar un perfil o al ejecutar **Arrancar todo**. Más en las [notas del dispositivo](docs/DEVICE.md).

## Ajustes

La capturadora no pide confirmación: el interruptor **Capturadora activada** de Ajustes la enciende y la apaga, y Baird abre el dispositivo solo mientras alguien mira (un visor, una grabación o un asistente). Si un asistente pide la imagen en directo con la capturadora apagada, Baird la enciende para esa llamada.

La fuente de monitor de Windows es opcional. Captura la pantalla elegida con sonido del sistema en bucle y una pista de micrófono si se activa. El [contrato de fuentes](docs/CAPTURE_SOURCES.md) explica el ajuste de proceso y la API de selección.

Captura activada o no (desactivada libera la capturadora para otros programas), captura siempre activa opcional, dispositivo, entrada de audio (HDMI o línea), formato de captura, duración del clip, ventana de memoria (10–600 s), carpeta de medios, tamaño y bitrate de las copias ligeras, OCR automático, atajos globales y su combinación (con un modificador y distintas entre sí). El copilot tiene su bloque (`copilot`): si un asistente puede dibujar sobre el directo (el interruptor está en el botón Copilot), el tamaño de la imagen que recibe al mirar, los minutos tras los que se cierra una sesión que nadie toca y el idioma en que Windows lee la pantalla.

El productor de monitor requiere un adaptador de privacidad antes de abrir la pantalla o el audio. [Contrato de privacidad](docs/CAPTURE_SOURCES.md)

## Conexión con Faustus y Hoard Hub

El Hub arranca y para la app desde su ficha, y el manifiesto `faustus-plugin.json` la registra en Faustus. Las capturas y clips se pueden mandar a un chat nuevo de Faustus, y los avisos de vigilancia salen por el bus de la familia y por el Hub.

`mcp_server.py` es un puente MCP stdio (arranca la app si no está en marcha). Herramientas:

| Grupo | Herramientas |
|---|---|
| Fuentes | `source_list`, `source_select`, `source_undo` |
| Captura | `capture_status`, `screen_look`, `snapshot_save`, `clip_save`, `record_start`, `record_pause`, `record_resume`, `record_stop` |
| Biblioteca | `media_list`, `media_look`, `media_light_copy`, `media_copy`, `media_reveal`, `media_rename`, `media_delete`, `jobs_list` |
| Texto | `media_search`, `media_ocr`, `ocr_reindex` |
| Faustus | Con `send_to_faustus`, usa `at_seconds` para un fotograma o `moments` para una secuencia de hasta 60 instantes en segundos. Puedes tomar los tiempos de `media_search` y añadir la pregunta en `message`. Las imágenes idénticas se adjuntan una sola vez y conservan todas sus marcas de tiempo. |
| Vigilancia | `watch_list`, `watch_add`, `watch_update`, `watch_remove`, `watch_check`, `watch_events`, `hotkeys_status` |
| Copilot | `copilot_show`, `copilot_wait`, `copilot_look`, `copilot_find`, `copilot_status`, `copilot_stop`, `copilot_compare`, `copilot_forget`, `copilot_goto` |
| Guía ilustrada | `media_guide` recibe `name`, un título opcional en `title` y `steps` con `seconds` y `note`. |
| Ajustes | `settings_get`, `settings_set` |

`snapshot_save` y `screen_look` aceptan `region`. Los mismos manejadores sirven a la interfaz web (`POST /api/ui/call`) y a `POST /api/agent/call` (token Bearer en `data/mcp-token`).

`source_list` devuelve las fuentes disponibles y la pantalla elegida. `source_select` prepara la fuente y devuelve un token para `source_undo` si cambia la elección. La pantalla local empieza apagada. Para encenderla, usa el interruptor junto a la pantalla elegida en Ajustes de Baird y pulsa el atajo de Windows que aparece. Las herramientas de captura, grabación y copiloto aceptan `source` con `mode` y `monitor` para comprobar qué fuente van a usar. Al apagar la pantalla local se descartan las capturas, los clips y las miradas del copiloto pendientes. Los archivos ya guardados se consultan en la biblioteca. El overlay de escritorio y la integración conjunta del selector y la privacidad se entregan por separado. [Contrato de fuentes para agentes](docs/AGENT_SOURCES.md)

La app lleva además procedimientos de la biblioteca de skills de la familia para los agentes que se conectan (`screen-capture-evidence`, `systematic-debugging`): aparecen en lo que el agente lee al conectarse, se leen con `skills_list` y `skill_read`, se buscan y asignan con `skills_library` y `skills_assign`, y se ofrecen como prompts. Se eligen en `/api/agent/skills/page` o en la pestaña Skills del Hub.

## API HTTP

Envía `{}` a `POST /copilot/compare` para fijar la vista y luego `{"reference":"ID","expected":"Guardado"}` para compararla. También puedes usar el ID de una imagen reciente de `copilot_look` para comparar el mismo recorte. Usa `POST /copilot/forget` con la referencia fijada, `POST /copilot/user` con `{"action":"goto","step":2}` para volver a un paso y `POST /api/media/{name}/guide` con `{"steps":[{"seconds":1.5,"note":"Abrir menú"}]}` para guardar una guía.

| Ruta | |
|---|---|
| `GET /api/health` | servicio, estado de la captura, resolución de entrada |
| `GET /api/status` | captura, grabación, trabajos, visores y tiempos de reintento |
| `POST /api/capture/retry` | adelanta un reintento pendiente mientras haya demanda, dentro del límite horario; `?manual=true` (el botón del directo) abre una vez por encima de él |
| `POST /api/snapshot`, `/api/clip`, `/api/record/start`, `/api/record/pause`, `/api/record/resume`, `/api/record/stop` | controles de captura y grabación |
| `GET /api/media`, `GET /media/{name}`, `GET /api/thumb/{name}` | biblioteca, archivos, miniaturas |
| `POST /api/media/{name}/copy` · `/reveal` · `/light` · `/rename`, `DELETE /api/media/{name}` | acciones sobre archivos |
| `POST /api/snapshot` con `{"region": {x,y,w,h,unit}}` | captura de una zona |
| `POST /api/media/{name}/annotate` · `/faustus` · `/ocr` | copia anotada (PNG como data URL), borrador en Faustus (archivo entero, `at_seconds` o `moments`), lectura de texto |
| `GET /api/search?q=`, `GET /api/ocr/status`, `POST /api/ocr/reindex` | búsqueda por texto en las capturas |
| `GET/POST /api/watch`, `PUT/DELETE /api/watch/{id}`, `POST /api/watch/{id}/check`, `GET /api/watch/events` | reglas de vigilancia |
| `GET /api/hotkeys` | estado del ayudante de atajos globales |
| `GET/PUT /api/settings`, `GET /api/devices` | ajustes (`enhance` es un objeto y una actualización parcial conserva las demás claves) |
| `GET /api/input/status`, `POST /api/input/{role}/enabled`, `POST /api/input/{role}/restart`, `POST /api/input/restart` | Estado de las placas Bluetooth, activación o desactivación, reinicio de una por USB y reinicio de las dos en una sola pasada |
| `GET /copilot` | lo que lee un asistente para guiar a la persona: cómo están las cosas y cómo se maneja el copilot, en texto plano |
| `POST /copilot/show`, `/copilot/wait`, `/copilot/stop` | mostrar pasos (o solo decir algo), esperar a que la persona necesite al asistente, terminar la sesión; `show` y `wait` responden con los eventos y, cuando hacen falta ojos, `look_url` |
| `GET /copilot/look.jpg`, `GET /copilot/text` | la pantalla en un JPEG pequeño (`?w=`, `?region=x,y,w,h`); cada texto que hay en ella con su sitio (`?q=` busca uno) |
| `GET /copilot/state`, `WS /copilot/ws`, `POST /copilot/user` | lo que dibuja la página, enviado en cada cambio, y los botones de la persona (next, back, help, say, stop) |
| `WS /api/live` | MP4 fragmentado en directo (`init` JSON, segmento de inicio, fragmentos; `reset` empieza un flujo nuevo). Si la mejora está activa, el flujo muestra la imagen mejorada. Usa `?view=raw` para ver la original |

Un perfil aislado del Hub arranca con una carpeta de medios vacía dentro de sus datos. La captura y los atajos globales vienen desactivados, y la vigilancia en segundo plano permanece parada en ese perfil.

## Pruebas

```
.venv\Scripts\python -m pytest
```

`BAIRD_FAKE=1` sustituye la capturadora por una carta de ajuste de ffmpeg (la usan las pruebas y las demostraciones). `BAIRD_FAKE_SOURCE=<fichero de vídeo>` reproduce ese fichero en bucle como fuente de prueba.

## Estructura del proyecto

| Ruta | Contenido |
|---|---|
| `baird_hoard/` | Aplicación: captura, flujo en directo, biblioteca de medios, OCR, reglas de vigilancia, copilot, atajos y API |
| `baird_hoard/static/` | Interfaz web |
| `native/` | Ayudante `bairdcap` que lee el dispositivo (fuente y binario compilado); `bairdocr.ps1`, el OCR de Windows con el que el copilot lee la pantalla |
| `mcp_server.py` | Puente MCP |
| `docs/DEVICE.md` | Cómo funciona la captura |
| `tests/` | Pruebas |
| `data/` | Ajustes, miniaturas, registros y token de MCP |

## Memoria central

El bloque `x-knowledge` del manifiesto declara los tipos de escritura en la memoria central (ninguno) y los eventos que se pueden indexar (`baird.recording.published`).

## Licencia

MIT. Componentes de terceros en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
