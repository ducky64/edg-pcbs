//! Wireless network, as a station.

use embassy_executor::Spawner;
use embassy_futures::join::join;
use embassy_sync::watch::DynSender;
use embassy_time::{Duration, Timer};
use esp_hal::peripherals;
use esp_hal::rng::Rng;
use esp_radio::wifi::sta::StationConfig;
use esp_radio::wifi::{AuthenticationMethodConfig, Config, ControllerConfig, Interface, PowerSaveMode, WifiController};
use static_cell::StaticCell;

use crate::buffers::{HTTP_TASKS, HttpBuffers};
use crate::http::{JpegSource, http_task};
use crate::net::{self, StackResources};
use crate::prelude::*;
use crate::wifi_config::NETWORKS;

const RETRY_DELAY: Duration = Duration::from_secs(5);

/// Starts the interface and its server, then keeps it connected and reports whether it has an address
#[embassy_executor::task]
pub async fn wifi_task(
    spawner: Spawner,
    mut wifi: peripherals::WIFI<'static>,
    http_buffers: &'static mut [HttpBuffers; HTTP_TASKS],
    jpegs: JpegSource,
    online: DynSender<'static, bool>,
) {
    static RESOURCES: StaticCell<StackResources> = StaticCell::new();

    if NETWORKS.is_empty() {
        info!("WiFi: no networks configured");
        return;
    }

    let rng = Rng::new();
    let seed = u64::from(rng.random()) << 32 | u64::from(rng.random());
    let (stack, runner) = embassy_net::new(
        Interface::station(),
        net::config(),
        RESOURCES.init_with(StackResources::new),
        seed,
    );
    spawner.spawn(unwrap!(net_task(runner)));
    for buffers in http_buffers {
        spawner.spawn(unwrap!(http_task("WiFi", stack, buffers, jpegs)));
    }

    let connect = async {
        loop {
            match WifiController::new(wifi.reborrow(), controller_config()) {
                Ok(controller) => stay_connected(controller).await,
                Err(err) => error!("WiFi: failed to start: {}", err),
            }
            Timer::after(RETRY_DELAY).await;
        }
    };
    join(connect, net::report_address("WiFi", stack, online)).await;
}

/// Limits buffers so WiFi leaves room on the heap
fn controller_config() -> ControllerConfig {
    ControllerConfig::default()
        .with_rx_queue_size(16)
        .with_tx_queue_size(16)
        .with_dynamic_rx_buf_num(16)
        .with_dynamic_tx_buf_num(16)
}

async fn stay_connected(mut controller: WifiController<'_>) {
    if let Err(err) = controller.set_power_saving(PowerSaveMode::None) {
        warn!("WiFi: could not disable power saving: {}", err);
    }

    loop {
        for &(ssid, password) in NETWORKS {
            let Some(config) = station_config(ssid, password) else {
                error!("WiFi: the name or password of {} is too long", ssid);
                continue;
            };
            if let Err(err) = controller.set_config(&config) {
                error!("WiFi: configuration for {} rejected: {}", ssid, err);
                continue;
            }
            info!("WiFi: connecting to {}", ssid);
            match controller.connect_async().await {
                Ok(_) => {
                    info!("WiFi: connected to {}", ssid);
                    controller.wait_for_disconnect_async().await.ok();
                    warn!("WiFi: disconnected from {}", ssid);
                    break; // start over from the first network
                }
                Err(err) => warn!("WiFi: could not connect to {}: {}", ssid, err),
            }
        }
        Timer::after(RETRY_DELAY).await;
    }
}

fn station_config(ssid: &str, password: &str) -> Option<Config> {
    let authentication = if password.is_empty() {
        AuthenticationMethodConfig::Open
    } else {
        AuthenticationMethodConfig::Wpa2Personal(password.try_into().ok()?)
    };
    let config = StationConfig::default()
        .with_ssid(ssid.try_into().ok()?)
        .with_authentication(authentication);
    Some(Config::Station(config))
}

#[embassy_executor::task]
async fn net_task(mut runner: embassy_net::Runner<'static, Interface>) -> ! {
    runner.run().await
}
