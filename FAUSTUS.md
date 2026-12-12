# Baird's Hoard — what it can and cannot do

App id `baird`, service `bairds-hoard`, port 5232, MCP stdio bridge `mcp_server.py` with images as MCP image content. Connector preset: its own `faustus-plugin.json` (adopted from Faustus with *Add* on the discovered app).

## Can

- Build Bluetooth keyboard and mouse macros in the input panel. `input_macro_save` takes a name, cycle interval and ordered steps. Use `move` or `click` with normalized x/y, or `text` with a printable line of up to 240 characters. Baird schedules playback and sends each action to its paired device. Each step accepts a delay. Use `input_macro_start` with `repeat=false` for one run, `input_macro_status` for progress, and `input_macro_stop` to cancel pending steps. The original `mouse_routine_*` names use the same store and player.

- Keep the Bluetooth boards working unattended. `input_status` reports, per board, USB presence, the switch, the paired link, `ready` (the link has settled after a reconnection), firmware version, uptime, Bluetooth drops since it started, the latest error and why it last restarted. The board's program restarts itself after an unexpected error and the board advertises again after every drop. `copilot_press_keys` presses shortcuts and keys that are not text on the HDMI computer during an active copilot session: `keys` is one shortcut (`ctrl+enter`) or a sequence separated by spaces (`ctrl+k ctrl+s`), `times` repeats it, up to 40 presses per call; modifiers ctrl, shift, alt, altgr, win; named keys such as enter, esc, tab, supr, arrows and f1-f24; any other key is its character in the Spanish layout. The panel offers the same as **Enviar atajo** (`POST /api/keyboard/keys`). It needs firmware 5 on the keyboard board. A shortcut the board does not confirm is never repeated by Baird. A write (`mouse_move`, `mouse_click`, `copilot_type_text`, `copilot_press_keys`, macros) waits up to 6 s for a link that has just dropped. A pointer move is repeated once after a radio error. A click or a line of text is never repeated by Baird. `input_restart` restarts one board over USB, and the **Reconectar** button next to the switches does it for both. A running board does not answer when the host enumerates its USB port again, for example after the PC restarts. A board without USB therefore restarts itself after 20 seconds, then after 1, 5, 15 and every 60 minutes until the port answers, and counts those restarts in `usb_resets`. `stuck: true` in `input_status` means Windows sees a powered USB device that does not answer: the board restarts itself, and needs replugging only if it stays that way. `deaf: true` means the board's serial port has stopped answering Windows while the board is still on USB. Baird never waits on such a port, so the other board keeps working. After 10 seconds Baird restarts the blocked board through its drive (firmware 4 restarts when `baird-restart.txt` on its drive changes), at most once every 90 seconds, and `input_restart` and **Reconectar** fall back to the same way. A port tends to block when it is opened while the other board is starting, so **Reconectar** restarts both boards in one pass (`POST /api/input/restart`) and Baird opens no port for 10 seconds after any restart: reads return the last state with `busy: true` and writes wait. Each change of a board's state is written to the log as `baird.input`.

- Show another computer's screen live (HDMI → AVerMedia GL310 / C875) in the Hoard window or a browser tab, with
  sound, < 1 s delay, no re-encoding.
- With the monitor profile enabled, show an explicitly selected local display with system loopback and optional microphone. `source_list` reports the choice, activation and available identities. `source_select` stages a choice and `source_undo` restores the previous choice with a local display off. The person activates the selected display with the switch in Baird's Settings and the Windows shortcut it shows. Revocation discards pending snapshots, clips and copilot looks. Capture, recording and copilot accept an optional `source` object to check the expected source.
- Select a capture source with `source_list`, `source_select` and `source_undo`. With a local display backend and the
  family's screen policy available, Baird shows the selected display after the person starts viewing from the source bar.
  Both local modes start off. Baird stops local capture when screen privacy blocks it. See [Capture source bar](docs/SOURCE_CONTROLS.md).
- Screenshot of the current frame (PNG/JPG) — button, key `C`, `snapshot_save`, or `screen_look` (returns the image
  to the assistant; `save=false` leaves no file).
- Save the last N seconds (default 30, up to the memory window of 10–600 s) as MP4 instantly — `B`, `clip_save`.
- Transcribe a document as it scrolls with `transcribe_start` (optional `region`) and `transcribe_stop`. Poll `capture_status.transcription` for progress and the final HTML path. The full recording stays in the library. Views are sampled twice per second and changed pictures are kept with local Windows OCR. Select the document area and scroll with overlap for a cleaner transcript. Optional `detail` values are `document` and `code`. The GPU pass starts after the Windows HTML is saved. Poll `capture_status.transcription.detail`, or use `transcribe_reread(name, mode)` on an existing Baird HTML and `transcribe_cancel_reread` to stop. The code mode expects a crop starting at the code margin. It flags uncertain lines. An unflagged line is still machine-read.
- To enable the local second pass, set `unlimited-ocr.json` in Baird's data directory with absolute `python` and `model` paths and optionally a `gpu` index or list. The existing runtime needs PyTorch CUDA, Transformers with native `UnlimitedOcrForConditionalGeneration`, Pillow, NumPy and SciPy. The model directory contains the official Baidu Unlimited-OCR base weights and tokenizer. The worker loads local files, requests a GPU lease and exits after the job.
- Record picture and sound with `record_start`, pass `interval_seconds` (1–60) for a silent MP4 with one sample per interval, or pass `change=true` for a silent MP4 that keeps a frame only when the screen changes (each distinct screen once; held pages and lock screens collapse; independent of the source's pace — best for a document or a reader like Gargantua). Both silent modes are AV1 when available, otherwise H.264; `status.recording.sampling` is `interval` or `change`. Use `media_look` with `at_seconds` to read a saved sample. The paired `record_pause` and `record_resume` tools accept the same recording target. `record_stop` saves the active spans to MP4. Baird also keeps the recording when the picture is lost. `R` starts or stops from the page.
- Library of screenshots, clips and recordings (`media_list`, newest first, with absolute paths): drag a card out
  (real file drag in the Hoard window, `DownloadURL` in a browser tab), copy the file to the Windows clipboard
  (`media_copy`), show in Explorer, rename, light 720p copy for chats (`media_light_copy`, NVENC or x264), delete to
  the Recycle Bin (`media_delete`, confirm=true).
- Enhance the picture on a spare GPU (`enhance_set`, `enhance_status`, `enhance_benchmark`, `media_enhance`; the "Mejorar" button in the UI): noise
  reduction (`light` on the CPU, `medium` and `strong` on the GPU), upscaling ×1.5/×2/×3 (up to 3840 px wide), sharpening 0..1, frame-rate
  interpolation (`blend` live, `mci` for saved files, target `interpolate_fps`) and HDR10 (saved files only: HEVC Main10, PQ, BT.2020). Each effect has
  its own setting. While `enabled`, the live view, clips and recordings use the enhanced picture (`record` off keeps them original); screenshots and
  `screen_look` are always the original; a clip whose span the live chain has not covered yet is made from the original and enhanced with the same chain, so it is as long as asked; the WebSocket accepts `?view=raw`. The chain is ffmpeg: Vulkan filters (libplacebo, `nlmeans_vulkan`) and
  NVENC on the GPU in `enhance.gpu` (default 2), x264 and CPU filters when Vulkan or NVENC are missing; what was left out and why is in
  `enhance_status.live.chain.skipped`. `enhance_benchmark` (source `demo`, `live` or a saved video) gives ms per frame of the baseline and of each
  effect and whether the whole chain fits the frame time. `media_enhance` writes "<name> (mejorado).mp4" as a background job (the original stays); with
  effects named it uses only those, with none it uses the saved ones.
- Reuse the MCP session. To check a screen again, call `copilot_look` with `if_changed_since` set to the last
  `look` ID. A fresh, byte-identical JPEG at the same size and crop returns `same_image=true` and a new ID
  without sending the image again. Use the newest ID next time. Keep `image=true` for this option.
  Use `screen_look(save=false)` to view the source without creating a library file.
- Pin a temporary view with `copilot_compare` and pass its `reference` back to compare a fresh image. A recent
  `copilot_look` image ID also works for the same crop. Mark coordinates stay relative to your last look. Use
  `text=true` to compare OCR lines or `expected` to check a whole line. Check the picture before reporting success.
  `copilot_forget` releases the pin. `copilot_goto` selects a 1-based step and wakes a wait with `jump`.
  Check `skipped` for unconfirmed steps even at the end of the list.
- Turn a video into a searchable HTML guide with `media_guide` using `name`, optional `title` and up to 60
  `steps` such as `[{"seconds":1.5,"note":"Open the menu"}]`. The saved guide links back to each moment.
- Review the recent past with **Repasar** (`Shift+B`) or `clip_save` followed by `media_look` with the clip name and
  `at_seconds` (defaults to the first frame). Replaying a saved video does not interrupt the live player.
- Settings (`settings_get` / `settings_set`): capture on/off, optional `capture_always_on`, device, audio input (HDMI/line), screenshot format, clip
  length, memory window, media folder, light-copy size and bitrate.
- Capture only a zone: drag a rectangle over the live view (key `Z`) or pass `region` (`{x,y,w,h,unit}`, pixels or
  fractions) to `snapshot_save` / `screen_look`.
- Annotate a capture (arrows, boxes, text) in the UI; it is saved as a new file "(anotada)" and the original is never
  touched.
- Send a file to a new Faustus draft (`send_to_faustus`, card button). Pass a video hit's `moments[].seconds` from
  `media_search` as `at_seconds` or click **Enviar fotograma** to attach only that JPEG frame (up to 3840 pixels
  on the long side) and include the source name and time. For a sequence, pass `moments` instead, e.g.
  `{"name":"clip.mp4","moments":[0,1.5,4],"message":"What changed?"}`. The draft lists up to 60 times
  in order, referencing identical JPEGs by the same attachment number. Omit both time options for the entire file. Faustus
  is found from `BAIRD_FAUSTUS_URL`, the Hub's placement, or this PC (7000, 7001).
- For code, call `copilot_inspect` with a region in full input pixels. Read punctuation from the native PNG. Optional OCR uses that crop.
- In an active HDMI session, group up to eight predictable inputs with `copilot_act`. Pass a region for native feedback and optionally its latest `pixels` as `require_pixels`. Check focus separately. Board acknowledgements and visible changes alone cannot confirm the intended result. Inspect the image before continuing and never replay uncertain input.
- In an active HDMI session, use `copilot_browser_search` for searches explicitly requested on the remote PC.
  Verify Chrome is focused on Windows or specify the known pinned `taskbar_slot` (1–9) for a new window.
  Pass `query` as plain words. Default mode leaves a draft. Set `submit=true` to press Enter after the
  address bar passes OCR. Check `state`, `typed`, `submitted`, `timings_ms` and the picture. A null acknowledgement
  is uncertain. Never retype or submit on a timeout without checking. `page_visible` confirms visible query text.
- Read the text of screenshots (OCR through Kafka and the Hub, in the background) and search by text
  (`media_search`, `media_ocr`, `ocr_reindex`, search bar). Needs the Hub and Kafka running; otherwise it retries.
- Watch the screen and alert (`watch_*`, "Vigilar" button): rules "something changes in a zone" (threshold %, or
  stays still N s) or "text appears/disappears" (OCR). An alert saves an "Aviso" capture, emits `baird.watch` on the
  family bus and sends a Hub notification.
- Guide the person live on the other computer's screen, copilot mode (`copilot_show`, `copilot_wait`, `copilot_look`, `copilot_find`,
  `copilot_status`, `copilot_stop`; the same over HTTP under `/copilot`, and `GET /copilot` is the page an assistant reads to start: what
  it is, where things stand, how to drive it). `copilot_show` takes steps: `say` (the subtitle under the picture), `hint`, and marks drawn
  over the live picture: `click` / `dbl` / `right` (a red dot), `type` (the text to type, at its field), `keys`, `box`, `arrow` (a drag),
  `note`. A place is coordinates of the last `copilot_look` or a text on screen (`"click": "Guardar"`, `{"find", "nth", "near", "side",
  "dx", "dy"}`): Baird finds it with the OCR of Windows on this PC, follows it when the page scrolls, shows it when it comes on screen
  and says when the same text is there twice (`several_on_screen`) or never comes (`anchor_missing`). Baird ends each step by itself
  (`until`: `auto` = the screen changes around the mark or anywhere but a notification corner, or the typed text shows up; `manual`;
  `{"text"}`, `{"gone"}`, `{"after"}`, `{"change": [x, y, w, h]}`), so one call shows a whole plan and waits (`wait_s`); it answers with
  the events (advanced, done, help, say, stalled, anchor_missing, stopped) and the picture when eyes are needed. `message` is the
  assistant talking in the conversation beside the picture; the person answers there (event `say`), presses Hecho / Atrás / Ayuda /
  Parar, and can have it all read aloud. `copilot_look` returns a small picture (1024 px by default, `region` zooms, `text=true` lists
  every text with its place, `image=false` only the list) and saves nothing. Text that arrives garbled from a Windows console is put
  right. A session nobody touches ends after `copilot.idle_minutes` (15); `copilot.enabled` (the switch in the Copilot button) turns it
  all off.
- Track a moving control with "marks":[{"box":[40,80,120,40],"track":"<look ID>"}] in a step of copilot_show or POST /copilot/show.
  Use the rectangle in pixels of the named copilot_look image (HTTP header X-Copilot-Look). Also works with click, dbl and right.
  The step defaults to manual completion so scrolling does not advance it. copilot_status reports tracking per mark and the matched
  box in full-screen fractions. Only following draws a mark. Missing and ambiguous recover automatically when unique, waiting
  means the picture is not ready, and expired requires a new look. The reference stays in memory. Large changes of scale or
  appearance may require a new reference.
- When the selected source is **Overlay**, the same copilot session puts its marks and instruction bar on that display.
  Hide it with Ctrl+Alt+Shift+F10 or the button in Baird's guide bar. The conversation and its controls stay in Baird.
  Windows excludes the layer from capture by default. See [Copilot on the monitor](docs/COPILOT_OVERLAY.md).
- Always-on-top mini view (button / key `P`, browser Picture-in-Picture).
- Global shortcuts for capture (default Ctrl+Alt+C) and clip (Ctrl+Alt+X) even without focus, configurable in
  Settings (`hotkeys_status`). A small helper process registers them with Windows and dies with the app.
- Recover by itself after the device is unplugged, the other computer sleeps or the cable is pulled (states
  `no_device`, `no_signal`, `rate_limited`, back to `running` when the picture returns).
- Open capture on demand (live viewer, recording, enabled watch rule or picture tool), then release it after ten
  idle seconds. Consecutive failures back off at 15 s, 1 min, 5 min and 15 min maximum. The `capture_retry` tool
  advances the next attempt with demand and shares the 12-per-hour limit; the viewer's **Apertura extra** button
  opens once past it. The Hub skips automatic startup.
- Notice when the device's driver stops responding (state `stuck`, with the hint to unplug and replug the USB cable),
  wait for a stuck helper to exit, then retry if capture is still requested.
  The helper never outlives the app.

## Cannot (by design or by the hardware)

- Change the encoder's bitrate, resolution or frame rate: the GL310 accepts the vendor property but ignores it; the
  stream is what the device sends (1080p30, ~6–7 Mb/s, key frame every second). The enhancement re-encodes its own copy; the device's stream is untouched.
- Show HDR in the live view (the browser path is SDR H.264) or run `mci` interpolation live (about 400 ms per 720p frame on the CPU; the live chain uses `blend`).
- Control the other computer (keyboard/mouse): a capture device only receives a picture. The copilot shows the person what to do; it
  does not do it.
- Know that a step is done when doing it changes nothing on screen, or only inside a right-hand corner: the person presses Hecho
  (Space). A screen that never goes still (a video playing) also leaves every step to the person.
- Draw the copilot's marks in the mini view (Picture-in-Picture shows only the picture) or read the screen's text off Windows
  (marks by coordinates still work there).
- Run on anything but Windows (DirectShow/KS capture).
- Share the device with another program while capture is on (turn capture off in Settings to free it).

## Where things are

- Files: `Videos\Baird` (setting `media_dir`). Data: `data/` (settings, media index, thumbnails, logs, `mcp-token`).
- Native helper: `native/bairdcap.cs` → `bairdcap.exe` (built on first start with the Windows C# compiler). Screen text for the
  copilot: `native/bairdocr.ps1` (Windows PowerShell 5.1 and `Windows.Media.Ocr`; started on first use, stopped when idle).
- Hardware notes are in `docs/DEVICE.md`. The capture contract, monitor selection, loopback and optional microphone track are in `docs/CAPTURE_SOURCES.md`. The agent API and selector and overlay integration points are in `docs/AGENT_SOURCES.md`.

## Skills for the agents that connect

This app carries procedures from the skill library of the family's workspace for the agents that connect to it: `screen-capture-evidence`, `systematic-debugging`. They are named in what an agent reads on connecting, read with `skills_list` and `skill_read`, searched and assigned with `skills_library` and `skills_assign`, and offered as prompts. The person chooses them on the skills page (`/api/agent/skills/page`) or in the hub's Skills tab; the `skills` block of `faustus-plugin.json` holds what the app asks for by default.
