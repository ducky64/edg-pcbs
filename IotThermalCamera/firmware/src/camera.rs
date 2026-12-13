//! Captures frames from the Lepton. This runs on its own core, since it must keep up with each segment of video.

use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::zerocopy_channel::Sender;
use embassy_time::{Delay, Duration, Instant, Timer, with_timeout};
use embedded_hal_async::digital::Wait;
use embedded_hal_async::i2c::I2c as I2cTrait;
use embedded_hal_async::spi::SpiDevice;
use embedded_hal_bus::spi::ExclusiveDevice;
use esp_hal::gpio::{Input, InputConfig, Level, Output, OutputConfig};
use esp_hal::i2c::master::I2c;
use esp_hal::peripherals;
use esp_hal::spi::Mode;
use esp_hal::spi::master::Spi;
use esp_hal::time::Rate;
use esp_hal::{dma_rx_buffer, dma_tx_buffer};
use lepton::{
    BOOT_DELAY_MS, CommandError, FrameAssembler, Lepton, LeptonVoSpi, PcolorLut, RESET_PULSE_US, VideoFormat, VideoMode,
};

use crate::buffers::Frame;
use crate::prelude::*;

/// The Lepton does its own contrast and coloring. Use Grey14 for grayscale, which has more timing margin.
pub const VIDEO_FORMAT: VideoFormat = VideoFormat::Rgb888;
const VIDEO_MODE: VideoMode = VideoMode::AgcHeq;
const COLORS: PcolorLut = PcolorLut::Fusion;

/// Segments are every 9.4 ms on the Lepton 3.x and 37 ms on the 2.x
const SEGMENT_TIMEOUT: Duration = Duration::from_millis(200);
const READY_TIMEOUT: Duration = Duration::from_secs(5);
const RETRY_DELAY: Duration = Duration::from_secs(2);
/// Consecutive failed segments before the Lepton is reset
const MAX_RESYNCS: u32 = 10;
const STATS_PERIOD: Duration = Duration::from_secs(10);

pub type SegmentBuffer = [u8; VIDEO_FORMAT.segment_len()];

pub struct CameraPeripherals {
    pub i2c: peripherals::I2C0<'static>,
    pub scl: peripherals::GPIO40<'static>,
    pub sda: peripherals::GPIO39<'static>,
    pub spi: peripherals::SPI3<'static>,
    pub dma: peripherals::DMA_CH1<'static>,
    pub sck: peripherals::GPIO1<'static>,
    pub mosi: peripherals::GPIO5<'static>,
    pub miso: peripherals::GPIO4<'static>,
    pub cs: peripherals::GPIO2<'static>,
    pub vsync: peripherals::GPIO6<'static>,
    pub power_down_n: peripherals::GPIO41<'static>,
    pub reset_n: peripherals::GPIO48<'static>,
}

/// `segment` must be in internal RAM, as it is written by DMA
#[embassy_executor::task]
pub async fn camera_task(
    p: CameraPeripherals,
    segment: &'static mut SegmentBuffer,
    mut frames: Sender<'static, CriticalSectionRawMutex, Frame>,
) {
    let mut power_down_n = Output::new(p.power_down_n, Level::Low, OutputConfig::default());
    let mut reset_n = Output::new(p.reset_n, Level::Low, OutputConfig::default());
    let _mosi = Output::new(p.mosi, Level::Low, OutputConfig::default()); // unused by the Lepton, but must not float
    let cs = Output::new(p.cs, Level::High, OutputConfig::default());
    let vsync = Input::new(p.vsync, InputConfig::default());

    // these are created here so their interrupts are handled on this core
    let i2c = unwrap!(I2c::new(p.i2c, Default::default()))
        .with_scl(p.scl)
        .with_sda(p.sda)
        .into_async();
    let spi_config = esp_hal::spi::master::Config::default()
        .with_frequency(Rate::from_mhz(20))
        .with_mode(Mode::_3);
    let spi = unwrap!(Spi::new(p.spi, spi_config))
        .with_sck(p.sck)
        .with_miso(p.miso)
        .with_dma(p.dma)
        .with_buffers(unwrap!(dma_rx_buffer!(4096)), unwrap!(dma_tx_buffer!(4096)))
        .into_async();
    let spi = unwrap!(ExclusiveDevice::new(spi, cs, Delay));

    let mut lepton = Lepton::new_i2c(i2c, Delay);
    let mut video = LeptonVoSpi::new(spi, vsync, Delay, VIDEO_FORMAT);

    loop {
        reset_n.set_low();
        power_down_n.set_low();
        Timer::after_millis(10).await;
        power_down_n.set_high();
        Timer::after_micros(RESET_PULSE_US.into()).await;
        reset_n.set_high();
        Timer::after_millis(BOOT_DELAY_MS.into()).await;

        match with_timeout(READY_TIMEOUT, configure(&mut lepton)).await {
            Ok(Ok(())) => {
                capture(&mut video, segment, &mut frames).await;
                warn!("Lepton: lost video, resetting");
            }
            Ok(Err(err)) => warn!("Lepton: setup failed: {}", err),
            Err(_) => warn!("Lepton: not ready"),
        }
        Timer::after(RETRY_DELAY).await;
    }
}

async fn configure<I2cType>(
    lepton: &mut Lepton<lepton::I2cTransport<I2cType>, Delay>,
) -> Result<(), CommandError<I2cType::Error>>
where
    I2cType: I2cTrait,
{
    while !lepton.is_ready().await? {
        Timer::after_millis(10).await;
    }

    let part_number = lepton.read_part_number().await?;
    info!(
        "Lepton: part {=[u8]:a}, serial {:x}, version {}",
        part_number,
        lepton.read_serial().await?,
        lepton.read_software_version().await?
    );

    lepton.config_video_mode(VIDEO_MODE).await?;
    lepton.config_video_format(VIDEO_FORMAT, COLORS).await?;
    lepton.enable_vsync().await?;
    Ok(())
}

/// Captures frames until the Lepton stops responding
async fn capture<SpiType, VsyncType>(
    video: &mut LeptonVoSpi<SpiType, VsyncType, Delay>,
    segment: &mut SegmentBuffer,
    frames: &mut Sender<'static, CriticalSectionRawMutex, Frame>,
) where
    SpiType: SpiDevice,
    VsyncType: Wait,
{
    let mut assembler = FrameAssembler::new(VIDEO_FORMAT);
    let mut consecutive_resyncs = 0;

    let mut captured = 0u32;
    let mut resyncs = 0u32;
    let mut skipped_segments = 0u32;
    let mut stats_time = Instant::now();

    video.resync().await;
    // each iteration is up to one frame, which keeps the same buffer throughout
    loop {
        let mut slot = frames.try_send();

        loop {
            match with_timeout(SEGMENT_TIMEOUT, video.read_segment(segment)).await {
                Ok(Ok(())) => consecutive_resyncs = 0,
                result => {
                    match result {
                        Ok(Err(err)) => debug!("Lepton: {}", defmt::Debug2Format(&err)),
                        _ => debug!("Lepton: no VSYNC"),
                    }
                    assembler.abort();
                    resyncs += 1;
                    consecutive_resyncs += 1;
                    if consecutive_resyncs > MAX_RESYNCS {
                        return;
                    }
                    video.resync().await;
                    continue;
                }
            }

            let Some(frame) = &mut slot else {
                // the encoder is behind, the segment is only read to stay synchronized
                skipped_segments += 1;
                assembler.abort();
                break;
            };
            if let Some(resolution) = assembler.push(segment, &mut frame.data[..]) {
                frame.resolution = resolution;
                captured += 1;
                break;
            }
        }
        // with a slot, the above only ends once the frame is complete
        if let Some(slot) = slot {
            slot.send_done();
        }

        if stats_time.elapsed() >= STATS_PERIOD {
            info!(
                "Lepton: {} frames, {} incomplete, {} resyncs, {} skipped segments in {} ms",
                captured,
                assembler.incomplete_frames(),
                resyncs,
                skipped_segments,
                stats_time.elapsed().as_millis()
            );
            (captured, resyncs, skipped_segments) = (0, 0, 0);
            stats_time = Instant::now();
        }
    }
}
