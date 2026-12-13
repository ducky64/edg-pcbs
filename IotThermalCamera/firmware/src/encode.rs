//! Compresses frames to JPEG.

use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::watch::DynSender;
use embassy_sync::zerocopy_channel::Receiver;
use embassy_time::{Duration, Instant};
use jpeg_encoder::{ColorType, Encoder, EncodingError, JfifWrite, SamplingFactor};
use lepton::{Resolution, VideoFormat};

use crate::buffers::{Frame, JpegSlots};
use crate::camera::VIDEO_FORMAT;
use crate::prelude::*;

const QUALITY: u8 = 90;
const STATS_PERIOD: Duration = Duration::from_secs(10);

#[embassy_executor::task]
pub async fn encode_task(
    mut frames: Receiver<'static, CriticalSectionRawMutex, Frame>,
    jpegs: &'static JpegSlots,
    newest: DynSender<'static, usize>,
) {
    let mut encoded = 0u32;
    let mut encode_time = Duration::from_ticks(0);
    let mut bytes = 0;
    let mut stats_time = Instant::now();

    loop {
        let mut frame = frames.receive().await;

        // clients may be reading the others, see JPEG_COUNT
        let newest_index = newest.try_get();
        let free = jpegs
            .iter()
            .enumerate()
            .filter(|(index, _)| Some(*index) != newest_index)
            .find_map(|(index, slot)| Some((index, slot.try_write().ok()?)));
        let Some((index, mut jpeg)) = free else {
            warn!("JPEG: no free buffer");
            frame.receive_done();
            continue;
        };

        let start = Instant::now();
        let resolution = frame.resolution;
        let result = encode(&mut frame.data[..], resolution, &mut jpeg.buffer[..]);
        frame.receive_done();
        match result {
            Ok(len) => {
                jpeg.len = len;
                drop(jpeg);
                newest.send(index);
                encoded += 1;
                encode_time += start.elapsed();
                bytes += len;
            }
            Err(err) => warn!("JPEG: encode failed: {}", defmt::Debug2Format(&err)),
        }

        if stats_time.elapsed() >= STATS_PERIOD && encoded > 0 {
            info!(
                "JPEG: {} frames in {} ms, average {} us and {} bytes, {} bytes of heap free",
                encoded,
                stats_time.elapsed().as_millis(),
                encode_time.as_micros() / u64::from(encoded),
                bytes / encoded as usize,
                esp_alloc::HEAP.free()
            );
            (encoded, encode_time, bytes) = (0, Duration::from_ticks(0), 0);
            stats_time = Instant::now();
        }
    }
}

/// Compresses a frame and returns the length. May overwrite the frame.
///
/// The encoder allocates its working memory, about 4 kB for a row of blocks, and frees it once done.
fn encode(frame: &mut [u8], resolution: Resolution, output: &mut [u8]) -> Result<usize, EncodingError> {
    let pixels = resolution.pixels();
    let color_type = match VIDEO_FORMAT {
        VideoFormat::Rgb888 => ColorType::Rgb,
        VideoFormat::Grey14 => {
            // with AGC, the 8-bit value is in the low byte of each big-endian pixel
            for pixel in 0..pixels {
                frame[pixel] = frame[2 * pixel + 1];
            }
            ColorType::Luma
        }
    };

    let mut writer = SliceWriter { output, len: 0 };
    let mut encoder = Encoder::new(&mut writer, QUALITY);
    encoder.set_sampling_factor(SamplingFactor::F_1_1);
    encoder.encode(frame, resolution.width() as u16, resolution.height() as u16, color_type)?;
    Ok(writer.len)
}

struct SliceWriter<'a> {
    output: &'a mut [u8],
    len: usize,
}

impl JfifWrite for SliceWriter<'_> {
    fn write_all(&mut self, data: &[u8]) -> Result<(), EncodingError> {
        let end = self.len + data.len();
        self.output
            .get_mut(self.len..end)
            .ok_or(EncodingError::Write(Default::default()))? // too long
            .copy_from_slice(data);
        self.len = end;
        Ok(())
    }
}
