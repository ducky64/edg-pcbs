A no-std, no-alloc, embedded-hal-async driver for the FLIR Lepton 2.x (80x60) and 3.x (160x120) thermal cameras.

The command interface is ported from [arduino-lepton](https://github.com/ducky64/arduino-lepton), which was tested on a
Lepton 3.5. The video interface is new, and has only been tested against simulated data.

- [`Lepton`] configures the device over I2C.
- [`LeptonVoSpi`] reads segments of video over SPI, synchronized to VSYNC.
- [`FrameAssembler`] combines segments into frames, and detects the resolution.

## Example

```rust,ignore
// after releasing reset and waiting BOOT_DELAY_MS
let mut lepton = Lepton::new_i2c(i2c, Delay);
while !lepton.is_ready().await.unwrap() {
    Timer::after_millis(10).await;
}
lepton.enable_vsync().await.unwrap();
lepton.config_video_mode(VideoMode::AgcHeq).await.unwrap();
lepton.config_video_format(VideoFormat::Rgb888, PcolorLut::Fusion).await.unwrap();

let mut video = LeptonVoSpi::new(spi, vsync, Delay, VideoFormat::Rgb888);
let mut assembler = FrameAssembler::new(VideoFormat::Rgb888);
video.resync().await;
loop {
    match video.read_segment(&mut segment).await {
        Ok(()) => if let Some(resolution) = assembler.push(&segment, &mut frame) {
            info!("new {}x{} frame", resolution.width(), resolution.height());
        },
        Err(_) => {
            assembler.abort();
            video.resync().await;
        }
    }
}
```
