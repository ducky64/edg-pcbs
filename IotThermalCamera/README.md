# IotThermalCamera Firmware

Demonstrator firmware for the ESP32-S3 on the IotThermalCamera board, in Rust with [embassy](https://embassy.dev/).
It brings up Ethernet (W5500) and WiFi, and streams the FLIR Lepton (2.x or 3.x) on both.

The visual camera, ToF sensor, USB PD controller, and LED coprocessor are not used.

> **Never connect USB while PoE is live.** The PoE converter is not isolated. This includes a grounded UART adapter.
> For bench work, open the PoE jumpers (JP1 and JP2) and power the board from USB, Ethernet can stay connected.

## Setup

1. Install the ESP32 Rust toolchain with [espup](https://github.com/esp-rs/espup):
   ```
   cargo install espup --locked
   espup install --targets esp32s3
   ```
   In each new shell, run `. ~/export-esp.sh` for the linker.
2. Install [probe-rs](https://probe.rs/docs/getting-started/installation/), 0.32 or later. On Linux, also install its
   [udev rules](https://probe.rs/docs/getting-started/probe-setup/). No debug probe is needed, this uses the USB JTAG
   built into the ESP32-S3.
3. Copy `firmware/src/wifi_config_sample.rs` to `firmware/src/wifi_config.rs` and set the networks.
   This file is ignored by git. An empty list disables WiFi.
4. On WSL, attach the board's USB device with [usbipd](https://github.com/dorssel/usbipd-win).

## Run

With the board powered from USB and the PoE jumpers open:
```
cd firmware
cargo run --release
```
This flashes the board and shows logs, including the address of each interface. To only show logs, use
`probe-rs attach --chip esp32s3 target/xtensa-esp32s3-none-elf/release/iot-thermal-camera`.
Logs are only available over USB, not the UART header, and are dropped if probe-rs falls behind.

Run `cargo test` from
the project root, not `firmware/`, for the host-side tests of the Lepton driver.

The LED blinks until either interface has an address, then is solid. The DHCP hostname is `iot-thermal-camera`.

| URL | |
|---|---|
| `http://<address>/` | Page with the video |
| `http://<address>/stream` | Video, as motion JPEG |
| `http://<address>/frame.jpg` | Single frame |

Each interface serves up to three connections at once. There is no authentication.

## Structure

- `lepton/`: driver for the Lepton, no-std and no-alloc.
- `firmware/`: built in its own directory, since it has a different toolchain and target.

```
core 1: camera --frames--> core 0: encode --JPEGs--> http on Ethernet
                                                 \-> http on WiFi
```

- Capture has its own core, since each segment of video must be read in time.
- Synchronization primitives are created in `main`, and each task is passed only the ends it needs.
- Frames, JPEGs, and network buffers are fixed-size and in PSRAM, see `buffers.rs`. The encoder never waits on a client,
  and slow clients skip frames.
- The heap is in internal RAM, and is only used by the WiFi driver and by `jpeg-encoder` for scratch space.

Set `VIDEO_FORMAT` in `camera.rs` to `Grey14` for grayscale, which has more timing margin.
The logs have frame, resync, and drop counts every 10 s.
