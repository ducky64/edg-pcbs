//! Serves the video over HTTP.

use embassy_net::Stack;
use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::rwlock::RwLockReadGuard;
use embassy_time::{Duration, with_timeout};
use picoserve::io::Write;
use picoserve::response::chunked::{ChunkWriter, ChunkedResponse, Chunks, ChunksWritten};
use picoserve::response::{Content, File, StatusCode};
use picoserve::routing::{get, get_service};
use picoserve::{Config, Router, Server, Timeouts};

use crate::buffers::{HTTP_TASKS, HttpBuffers, Jpeg, JpegSlots, NewestJpeg};

const PORT: u16 = 80;
const CONFIG: Config = Config::new(Timeouts {
    write: Duration::from_secs(5), // allows for brief WiFi dropouts
    ..Timeouts::const_default()
});
/// Ends a response when the camera has stopped, so the connection is not held forever
const FRAME_TIMEOUT: Duration = Duration::from_secs(10);

const NO_VIDEO: (StatusCode, &str) = (StatusCode::SERVICE_UNAVAILABLE, "No video from the camera\n");

/// Read access to the compressed frames
#[derive(Clone, Copy)]
pub struct JpegSource {
    pub slots: &'static JpegSlots,
    pub newest: &'static NewestJpeg,
}

/// Handles one connection at a time, forever
#[embassy_executor::task(pool_size = 2 * HTTP_TASKS)]
pub async fn http_task(
    name: &'static str,
    stack: Stack<'static>,
    buffers: &'static mut HttpBuffers,
    jpegs: JpegSource,
) {
    let app = Router::new()
        .route("/", get_service(File::html(include_str!("index.html"))))
        .route("/stream", get(async move || ChunkedResponse::new(Stream(jpegs))))
        .route(
            "/frame.jpg",
            get(async move || single_frame(jpegs).await.ok_or(NO_VIDEO)),
        );

    Server::new(&app, &CONFIG, &mut buffers.request)
        .listen_and_serve(name, stack, PORT, &mut buffers.tcp_rx, &mut buffers.tcp_tx)
        .await;
}

async fn single_frame(jpegs: JpegSource) -> Option<JpegContent> {
    let mut newest = jpegs.newest.receiver()?;
    let index = with_timeout(FRAME_TIMEOUT, newest.get()).await.ok()?;
    Some(JpegContent(jpegs.slots[index].read().await))
}

/// Keeps the frame locked until it is sent
struct JpegContent(RwLockReadGuard<'static, CriticalSectionRawMutex, Jpeg>);

impl Content for JpegContent {
    fn content_type(&self) -> &'static str {
        "image/jpeg"
    }

    fn content_length(&self) -> usize {
        self.0.len
    }

    async fn write_content<W: Write>(self, mut writer: W) -> Result<(), W::Error> {
        writer.write_all(self.0.data()).await
    }
}

/// Motion JPEG, where the browser replaces each frame with the next
struct Stream(JpegSource);

impl Chunks for Stream {
    fn content_type(&self) -> &'static str {
        "multipart/x-mixed-replace; boundary=frame"
    }

    async fn write_chunks<W: Write>(self, mut writer: ChunkWriter<W>) -> Result<ChunksWritten, W::Error> {
        // skips to the newest frame each time, so slow clients drop frames instead of falling behind
        if let Some(mut newest) = self.0.newest.receiver() {
            while let Ok(index) = with_timeout(FRAME_TIMEOUT, newest.changed()).await {
                let jpeg = self.0.slots[index].read().await;
                write!(
                    writer,
                    "--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {}\r\n\r\n",
                    jpeg.len
                )
                .await?;
                writer.write_chunk(jpeg.data()).await?;
                drop(jpeg);
                writer.write_chunk(b"\r\n").await?;
                writer.flush().await?;
            }
        }
        writer.finalize().await
    }
}
