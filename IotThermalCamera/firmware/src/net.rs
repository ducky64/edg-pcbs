//! Common between the network interfaces.

use embassy_net::{DhcpConfig, Stack};
use embassy_sync::watch::DynSender;

use crate::buffers::HTTP_TASKS;
use crate::prelude::*;

const HOSTNAME: &str = "iot-thermal-camera";

/// Each HTTP task, plus DHCP, and one spare
pub type StackResources = embassy_net::StackResources<{ HTTP_TASKS + 2 }>;

pub fn config() -> embassy_net::Config {
    let mut dhcp = DhcpConfig::default();
    dhcp.hostname = HOSTNAME.try_into().ok();
    embassy_net::Config::dhcpv4(dhcp)
}

/// Reports whether the interface has an address
pub async fn report_address(name: &str, stack: Stack<'static>, online: DynSender<'static, bool>) -> ! {
    loop {
        stack.wait_config_up().await;
        if let Some(config) = stack.config_v4() {
            info!("{}: up, http://{}/", name, config.address.address());
        }
        online.send(true);

        stack.wait_config_down().await;
        info!("{}: down", name);
        online.send(false);
    }
}
