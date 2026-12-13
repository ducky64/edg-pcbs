#![no_std]
#![no_main]

//! Demonstrator for the IotThermalCamera board: streams the FLIR Lepton over Ethernet and WiFi.
//!
//! Pinmap, all others are unused here:
//! - Ethernet, W5500: SCK 16, MOSI 15, MISO 7, CS 42, INT 38 (shared with the USB PD controller)
//! - Lepton video: SCK 1, MOSI 5 (held low), MISO 4, CS 2, VSYNC 6
//! - Lepton control: SCL 40, SDA 39, PWR_DWN_L 41, RESET 48 (shared with the visual camera)
//! - Status LED: 0 (active high)

mod buffers;
mod camera;
mod encode;
mod ethernet;
mod http;
mod net;
mod prelude;
mod wifi;
mod wifi_config; // if this is missing, copy wifi_config_sample.rs to wifi_config.rs and edit it

use defmt_rtt as _;
use embassy_executor::Spawner;
use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::rwlock::RwLock;
use embassy_sync::watch::Watch;
use embassy_sync::zerocopy_channel::Channel;
use embassy_time::Timer;
use esp_backtrace as _;
use esp_hal::clock::CpuClock;
use esp_hal::gpio::{Level, Output, OutputConfig};
use esp_hal::psram::{Psram, PsramConfig, PsramMode};
use esp_hal::ram;
use esp_hal::system::Stack;
use esp_hal::timer::timg::TimerGroup;
use lepton::Resolution;
use static_cell::{ConstStaticCell, StaticCell};

use buffers::{FRAME_COUNT, Frame, Jpeg, JpegSlots, NewestJpeg, PsramBuffers};
use camera::{CameraPeripherals, SegmentBuffer, camera_task};
use encode::encode_task;
use ethernet::{EthernetPeripherals, ethernet_task};
use http::JpegSource;
use prelude::*;
use wifi::wifi_task;

esp_bootloader_esp_idf::esp_app_desc!();

type OnlineWatch = Watch<CriticalSectionRawMutex, bool, 1>;

#[esp_hal::main]
async fn main(spawner: Spawner) -> ! {
    // synchronization primitives, tasks only get the ends they need
    static FRAMES: StaticCell<[Frame; FRAME_COUNT]> = StaticCell::new();
    static FRAME_CHANNEL: StaticCell<Channel<'static, CriticalSectionRawMutex, Frame>> = StaticCell::new();
    static JPEGS: StaticCell<JpegSlots> = StaticCell::new();
    static NEWEST_JPEG: NewestJpeg = Watch::new();
    static ETHERNET_ONLINE: OnlineWatch = Watch::new();
    static WIFI_ONLINE: OnlineWatch = Watch::new();

    static SEGMENT: ConstStaticCell<SegmentBuffer> = ConstStaticCell::new([0; _]);
    static CAMERA_STACK: StaticCell<Stack<{ 16 * 1024 }>> = StaticCell::new();
    static CAMERA_EXECUTOR: StaticCell<esp_rtos::embassy::Executor> = StaticCell::new();

    let p = esp_hal::init(esp_hal::Config::default().with_cpu_clock(CpuClock::max()));

    // only for WiFi, which needs internal RAM, and for the scratch space of the JPEG encoder
    esp_alloc::heap_allocator!(#[ram(reclaimed)] size: esp_bootloader_esp_idf::RECLAIMED_MEMORY_SIZE);
    esp_alloc::heap_allocator!(size: 96 * 1024);

    esp_rtos::start(TimerGroup::new(p.TIMG0).timer0);
    info!("IotThermalCamera");

    let psram = Psram::new(
        p.PSRAM,
        PsramConfig {
            mode: PsramMode::OctalSpi,
            ..Default::default()
        },
    );
    let buffers = unwrap!(PsramBuffers::new(psram), "PSRAM is missing");

    let frames = FRAMES.init(buffers.frames.each_mut().map(|data| Frame {
        data,
        resolution: Resolution::Lepton3,
    }));
    let (frame_sender, frame_receiver) = FRAME_CHANNEL.init(Channel::new(frames)).split();
    let jpeg_slots = JPEGS.init(
        buffers
            .jpegs
            .each_mut()
            .map(|buffer| RwLock::new(Jpeg { buffer, len: 0 })),
    );
    let jpegs = JpegSource {
        slots: jpeg_slots,
        newest: &NEWEST_JPEG,
    };

    let camera_peripherals = CameraPeripherals {
        i2c: p.I2C0,
        scl: p.GPIO40,
        sda: p.GPIO39,
        spi: p.SPI3,
        dma: p.DMA_CH1,
        sck: p.GPIO1,
        mosi: p.GPIO5,
        miso: p.GPIO4,
        cs: p.GPIO2,
        vsync: p.GPIO6,
        power_down_n: p.GPIO41,
        reset_n: p.GPIO48,
    };
    let segment = SEGMENT.take();
    esp_rtos::start_second_core(p.CPU_CTRL, CAMERA_STACK.init_with(Stack::new), move || {
        CAMERA_EXECUTOR
            .init_with(esp_rtos::embassy::Executor::new)
            .run(|spawner| spawner.spawn(unwrap!(camera_task(camera_peripherals, segment, frame_sender))))
    });

    spawner.spawn(unwrap!(encode_task(
        frame_receiver,
        jpeg_slots,
        NEWEST_JPEG.dyn_sender()
    )));

    let ethernet_peripherals = EthernetPeripherals {
        spi: p.SPI2,
        dma: p.DMA_CH0,
        sck: p.GPIO16,
        mosi: p.GPIO15,
        miso: p.GPIO7,
        cs: p.GPIO42,
        int_n: p.GPIO38,
    };
    spawner.spawn(unwrap!(ethernet_task(
        spawner,
        ethernet_peripherals,
        &mut buffers.ethernet_http,
        jpegs,
        ETHERNET_ONLINE.dyn_sender(),
    )));
    spawner.spawn(unwrap!(wifi_task(
        spawner,
        p.WIFI,
        &mut buffers.wifi_http,
        jpegs,
        WIFI_ONLINE.dyn_sender(),
    )));

    // the LED is solid with an address on any interface, otherwise it blinks
    let mut led = Output::new(p.GPIO0, Level::Low, OutputConfig::default());
    loop {
        if ETHERNET_ONLINE.try_get() == Some(true) || WIFI_ONLINE.try_get() == Some(true) {
            led.set_high();
        } else {
            led.toggle();
        }
        Timer::after_millis(250).await;
    }
}
