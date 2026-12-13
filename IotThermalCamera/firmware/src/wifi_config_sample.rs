//! Copy this to wifi_config.rs, which is ignored by git, and edit it there.

/// Networks to try in order, as (SSID, password). An empty password is an open network, an empty list disables WiFi.
pub const NETWORKS: &[(&str, &str)] = &[("your-ssid", "your-password")];
