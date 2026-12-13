//! Wired network, using the W5500.

use core::convert::Infallible;

use embassy_executor::Spawner;
use embassy_net_wiznet::chip::W5500;
use embassy_net_wiznet::{Device, Runner, State};
use embassy_sync::watch::DynSender;
use embassy_time::{Delay, Duration, Timer};
use embedded_hal::digital::{ErrorType, OutputPin};
use embedded_hal_bus::spi::ExclusiveDevice;
use esp_hal::Async;
use esp_hal::efuse::{InterfaceMacAddress, interface_mac_address};
use esp_hal::gpio::{Input, InputConfig, Level, Output, OutputConfig, Pull};
use esp_hal::peripherals;
use esp_hal::rng::Rng;
use esp_hal::spi::Mode;
use esp_hal::spi::master::{Spi, SpiDma};
use esp_hal::time::Rate;
use esp_hal::{dma_rx_buffer, dma_tx_buffer};
use static_cell::{ConstStaticCell, StaticCell};

use crate::buffers::{HTTP_TASKS, HttpBuffers};
use crate::http::{JpegSource, http_task};
use crate::net::{self, StackResources};
use crate::prelude::*;

const RETRY_DELAY: Duration = Duration::from_secs(5);

pub struct EthernetPeripherals {
    pub spi: peripherals::SPI2<'static>,
    pub dma: peripherals::DMA_CH0<'static>,
    pub sck: peripherals::GPIO16<'static>,
    pub mosi: peripherals::GPIO15<'static>,
    pub miso: peripherals::GPIO7<'static>,
    pub cs: peripherals::GPIO42<'static>,
    pub int_n: peripherals::GPIO38<'static>,
}

type SpiType = ExclusiveDevice<SpiDma<'static, Async>, Output<'static>, Delay>;

/// The W5500 reset is not connected to the microcontroller. The driver also does a software reset.
struct NoReset;

impl ErrorType for NoReset {
    type Error = Infallible;
}

impl OutputPin for NoReset {
    fn set_low(&mut self) -> Result<(), Self::Error> {
        Ok(())
    }

    fn set_high(&mut self) -> Result<(), Self::Error> {
        Ok(())
    }
}

/// Starts the interface and its server, then reports whether it has an address
#[embassy_executor::task]
pub async fn ethernet_task(
    spawner: Spawner,
    p: EthernetPeripherals,
    http_buffers: &'static mut [HttpBuffers; HTTP_TASKS],
    jpegs: JpegSource,
    online: DynSender<'static, bool>,
) {
    static STATE: ConstStaticCell<State<8, 8>> = ConstStaticCell::new(State::new());
    static RESOURCES: StaticCell<StackResources> = StaticCell::new();

    let cs = Output::new(p.cs, Level::High, OutputConfig::default());
    // open-drain without an external pull-up. Shared with the USB PD controller, which masks its interrupts by default.
    let mut int_n = Input::new(p.int_n, InputConfig::default().with_pull(Pull::Up));
    let spi_config = esp_hal::spi::master::Config::default()
        .with_frequency(Rate::from_mhz(20))
        .with_mode(Mode::_0);
    let spi = unwrap!(Spi::new(p.spi, spi_config))
        .with_sck(p.sck)
        .with_mosi(p.mosi)
        .with_miso(p.miso)
        .with_dma(p.dma)
        .with_buffers(unwrap!(dma_rx_buffer!(2048)), unwrap!(dma_tx_buffer!(2048)))
        .into_async();
    let mut spi = unwrap!(ExclusiveDevice::new(spi, cs, Delay));
    let mac = mac_address();

    // check for the chip with borrowed peripherals first, since the driver does not return them on an error
    loop {
        let mut state = State::<1, 1>::new();
        match embassy_net_wiznet::new::<_, _, W5500, _, _, _>(mac, &mut state, &mut spi, &mut int_n, NoReset).await {
            Ok(_) => break,
            Err(err) => warn!("Ethernet: W5500 not found: {}", defmt::Debug2Format(&err)),
        }
        Timer::after(RETRY_DELAY).await;
    }
    let (device, runner) = match embassy_net_wiznet::new(mac, STATE.take(), spi, int_n, NoReset).await {
        Ok(driver) => driver,
        Err(err) => {
            error!("Ethernet: W5500 failed: {}", defmt::Debug2Format(&err));
            return;
        }
    };
    info!("Ethernet: W5500 started, MAC {=[u8; 6]:x}", mac);

    let rng = Rng::new();
    let seed = u64::from(rng.random()) << 32 | u64::from(rng.random());
    let (stack, net_runner) = embassy_net::new(device, net::config(), RESOURCES.init_with(StackResources::new), seed);
    spawner.spawn(unwrap!(w5500_task(runner)));
    spawner.spawn(unwrap!(net_task(net_runner)));
    for buffers in http_buffers {
        spawner.spawn(unwrap!(http_task("Ethernet", stack, buffers, jpegs)));
    }

    net::report_address("Ethernet", stack, online).await
}

/// The last of the four MAC addresses allocated to each chip, which ESP-IDF also uses for Ethernet
fn mac_address() -> [u8; 6] {
    let mut mac = [0; 6];
    mac.copy_from_slice(interface_mac_address(InterfaceMacAddress::Station).as_bytes());
    mac[5] = mac[5].wrapping_add(3);
    mac
}

#[embassy_executor::task]
async fn w5500_task(runner: Runner<'static, W5500, SpiType, Input<'static>, NoReset>) -> ! {
    runner.run().await
}

#[embassy_executor::task]
async fn net_task(mut runner: embassy_net::Runner<'static, Device<'static>>) -> ! {
    runner.run().await
}
