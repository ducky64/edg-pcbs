//! Memory layout of the large buffers, which are in PSRAM, and the types which carry them between tasks.

use core::mem::{align_of, size_of};

use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::rwlock::RwLock;
use embassy_sync::watch::Watch;
use esp_hal::psram::Psram;
use lepton::{Resolution, VideoFormat};

/// One is filled by the camera while the other is encoded
pub const FRAME_COUNT: usize = 2;
const FRAME_LEN: usize = VideoFormat::Rgb888.max_frame_len();

/// Concurrent connections per network interface
pub const HTTP_TASKS: usize = 3;
/// On Ethernet and WiFi
const HTTP_TASKS_TOTAL: usize = 2 * HTTP_TASKS;

/// Every client can hold one, plus the newest, plus the one being written. This way, the encoder never waits on a client.
pub const JPEG_COUNT: usize = HTTP_TASKS_TOTAL + 2;
const JPEG_LEN: usize = 32 * 1024;

pub struct HttpBuffers {
    pub request: [u8; 2048],
    pub tcp_rx: [u8; 2048],
    pub tcp_tx: [u8; 16 * 1024],
}

/// Contents of PSRAM. This must be valid when zeroed, and must not contain atomics, which do not work in PSRAM.
#[repr(C)]
pub struct PsramBuffers {
    pub frames: [[u8; FRAME_LEN]; FRAME_COUNT],
    pub jpegs: [[u8; JPEG_LEN]; JPEG_COUNT],
    pub ethernet_http: [HttpBuffers; HTTP_TASKS],
    pub wifi_http: [HttpBuffers; HTTP_TASKS],
}

impl PsramBuffers {
    /// Places the buffers in PSRAM, or None if it is missing or too small
    pub fn new(psram: Psram) -> Option<&'static mut Self> {
        let (start, len) = psram.raw_parts();
        let buffers = start.cast::<Self>();
        if start.is_null() || len < size_of::<Self>() || start.addr() % align_of::<Self>() != 0 {
            return None;
        }
        // SAFETY: this is the only user of PSRAM, as it consumes the only Psram and PSRAM is not added to the heap.
        // The above checks size and alignment, and the fields are all bytes, which are valid when zeroed.
        unsafe {
            buffers.write_bytes(0, 1);
            Some(&mut *buffers)
        }
    }
}

/// An uncompressed frame
pub struct Frame {
    pub data: &'static mut [u8; FRAME_LEN],
    pub resolution: Resolution,
}

/// A compressed frame
pub struct Jpeg {
    pub buffer: &'static mut [u8; JPEG_LEN],
    pub len: usize,
}

impl Jpeg {
    pub fn data(&self) -> &[u8] {
        &self.buffer[..self.len]
    }
}

pub type JpegSlots = [RwLock<CriticalSectionRawMutex, Jpeg>; JPEG_COUNT];
/// Index of the newest slot, each client has a receiver
pub type NewestJpeg = Watch<CriticalSectionRawMutex, usize, HTTP_TASKS_TOTAL>;
