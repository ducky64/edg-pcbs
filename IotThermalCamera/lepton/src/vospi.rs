use embedded_hal_async::delay::DelayNs;
use embedded_hal_async::digital::Wait;
use embedded_hal_async::spi::SpiDevice;

use crate::registers::{PacketIdStruct, VideoFormat};

const HEADER_LEN: usize = 4; // ID and CRC
const PACKET_PIXELS: usize = 80;
const PACKETS_PER_SEGMENT: usize = 60;
const SEGMENT_NUMBER_PACKET: usize = 20;

impl VideoFormat {
    const fn packet_len(&self) -> usize {
        HEADER_LEN + PACKET_PIXELS * self.bytes_per_pixel()
    }

    /// Length of the buffer for [`LeptonVoSpi::read_segment`]
    pub const fn segment_len(&self) -> usize {
        self.packet_len() * PACKETS_PER_SEGMENT
    }

    /// Length of the largest frame, a Lepton 3 at 160x120
    pub const fn max_frame_len(&self) -> usize {
        Resolution::Lepton3.pixels() * self.bytes_per_pixel()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "defmt", derive(defmt::Format))]
pub enum VoSpiError<SpiError> {
    Spi(SpiError),
    /// Only discard packets were received
    NoVideo,
    /// Packets were not in order, the interface has lost synchronization
    OutOfOrder {
        expected: u16,
        received: u16,
    },
}

/// Video over SPI interface. SPI must be mode 3 and up to 20 MHz.
///
/// This is timing sensitive: each segment must be read before the next one, at up to 106 Hz.
pub struct LeptonVoSpi<SpiType, VsyncType, DelayType>
where
    SpiType: SpiDevice,
    VsyncType: Wait,
    DelayType: DelayNs,
{
    spi: SpiType,
    vsync: VsyncType,
    delay: DelayType,
    format: VideoFormat,
}

impl<SpiType, VsyncType, DelayType> LeptonVoSpi<SpiType, VsyncType, DelayType>
where
    SpiType: SpiDevice,
    VsyncType: Wait,
    DelayType: DelayNs,
{
    const RESYNC_MS: u32 = 200; // at least 185
    const MAX_DISCARDS: usize = 2 * PACKETS_PER_SEGMENT;

    /// Creates a device, with the format matching [`crate::Lepton::config_video_format`].
    /// Needs a [`Self::resync`] before the first read.
    pub fn new(spi: SpiType, vsync: VsyncType, delay: DelayType, format: VideoFormat) -> Self {
        Self {
            spi,
            vsync,
            delay,
            format,
        }
    }

    /// (Re-)synchronizes the interface by leaving it idle, with chip select deasserted
    pub async fn resync(&mut self) {
        self.delay.delay_ms(Self::RESYNC_MS).await;
    }

    /// Waits for VSYNC then reads a segment into the buffer, for use with [`FrameAssembler::push`].
    /// The buffer must be [`VideoFormat::segment_len`] long.
    ///
    /// Never completes without VSYNC, so use with a timeout. Needs a [`Self::resync`] after an error or cancellation.
    pub async fn read_segment(&mut self, buffer: &mut [u8]) -> Result<(), VoSpiError<SpiType::Error>> {
        let packet_len = self.format.packet_len();
        let buffer = &mut buffer[..self.format.segment_len()];

        self.vsync.wait_for_rising_edge().await.ok(); // without an edge, this reads discard packets and errors out

        let mut received = 0;
        let mut discards = 0;
        while received < PACKETS_PER_SEGMENT {
            // find the start by single packets, then read all the rest at once
            let count = if received == 0 {
                1
            } else {
                PACKETS_PER_SEGMENT - received
            };
            let first = received;
            self.spi
                .read(&mut buffer[first * packet_len..(first + count) * packet_len])
                .await
                .map_err(VoSpiError::Spi)?;

            // discard packets can be anywhere, if reading faster than the device produces data
            for index in first..first + count {
                let start = index * packet_len;
                let id = packet_id(&buffer[start..]);
                if id.is_discard() {
                    discards += 1;
                    continue;
                }
                let number = id.number().value();
                if number as usize != received {
                    return Err(VoSpiError::OutOfOrder {
                        expected: received as u16,
                        received: number,
                    });
                }
                if index != received {
                    buffer.copy_within(start..start + packet_len, received * packet_len);
                }
                received += 1;
            }
            if discards > Self::MAX_DISCARDS {
                return Err(VoSpiError::NoVideo);
            }
        }
        Ok(())
    }
}

fn packet_id(packet: &[u8]) -> PacketIdStruct {
    PacketIdStruct::from(u16::from_be_bytes([packet[0], packet[1]]))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "defmt", derive(defmt::Format))]
pub enum Resolution {
    /// 80x60, in one segment
    Lepton2,
    /// 160x120, in four segments
    Lepton3,
}

impl Resolution {
    pub const fn width(&self) -> usize {
        match self {
            Resolution::Lepton2 => 80,
            Resolution::Lepton3 => 160,
        }
    }

    pub const fn height(&self) -> usize {
        match self {
            Resolution::Lepton2 => 60,
            Resolution::Lepton3 => 120,
        }
    }

    pub const fn pixels(&self) -> usize {
        self.width() * self.height()
    }
}

/// Combines segments into frames, detecting the type of device from the video data
pub struct FrameAssembler {
    format: VideoFormat,
    resolution: Option<Resolution>,
    unnumbered: usize, // segments without a number, while detecting the resolution
    next_segment: u8,
    last_hash: Option<u32>,
    incomplete: u32,
}

impl FrameAssembler {
    /// A Lepton 3 repeats in cycles of 12 segments, of which 4 are numbered. This is two cycles.
    const DETECT_SEGMENTS: usize = 24;
    const LEPTON3_SEGMENTS: u8 = 4;

    pub const fn new(format: VideoFormat) -> Self {
        Self {
            format,
            resolution: None,
            unnumbered: 0,
            next_segment: 1,
            last_hash: None,
            incomplete: 0,
        }
    }

    /// Number of frames dropped after they started, from missing segments or calls to [`Self::abort`]
    pub fn incomplete_frames(&self) -> u32 {
        self.incomplete
    }

    /// Drops any frame in progress, eg after missing a segment or when the frame buffer changed
    pub fn abort(&mut self) {
        if self.next_segment != 1 {
            self.incomplete += 1;
            self.next_segment = 1;
        }
    }

    /// Adds a segment from [`LeptonVoSpi::read_segment`], returning the resolution if this completes a new frame.
    /// The frame buffer must be [`VideoFormat::max_frame_len`] long, and the same one until a frame completes.
    pub fn push(&mut self, segment: &[u8], frame: &mut [u8]) -> Option<Resolution> {
        let packet_len = self.format.packet_len();
        let number = packet_id(&segment[SEGMENT_NUMBER_PACKET * packet_len..])
            .segment()
            .value();

        if self.resolution.is_none() {
            if number != 0 {
                self.resolution = Some(Resolution::Lepton3);
            } else {
                self.unnumbered += 1;
                if self.unnumbered >= Self::DETECT_SEGMENTS {
                    self.resolution = Some(Resolution::Lepton2);
                }
            }
        }

        match self.resolution? {
            Resolution::Lepton2 => {
                // unique frames are at a third of the video rate
                let hash = self.hash(segment);
                if self.last_hash == Some(hash) {
                    return None;
                }
                self.last_hash = Some(hash);
                self.copy(segment, 0, frame);
            }
            Resolution::Lepton3 => {
                if number == 0 {
                    return None; // repeated frame, which is not to be used
                }
                if number != self.next_segment {
                    self.abort();
                }
                if number != self.next_segment {
                    return None; // wait for the start of a frame
                }
                self.copy(segment, number as usize - 1, frame);
                if number < Self::LEPTON3_SEGMENTS {
                    self.next_segment += 1;
                    return None;
                }
                self.next_segment = 1;
            }
        }
        self.resolution
    }

    fn payloads<'a>(&self, segment: &'a [u8]) -> impl Iterator<Item = &'a [u8]> {
        let packet_len = self.format.packet_len();
        segment
            .chunks_exact(packet_len)
            .take(PACKETS_PER_SEGMENT)
            .map(|packet| &packet[HEADER_LEN..])
    }

    /// Packets are in row order for both resolutions, with two per row for the Lepton 3
    fn copy(&self, segment: &[u8], index: usize, frame: &mut [u8]) {
        let payload_len = self.format.packet_len() - HEADER_LEN;
        let frame = &mut frame[index * payload_len * PACKETS_PER_SEGMENT..];
        for (destination, payload) in frame.chunks_exact_mut(payload_len).zip(self.payloads(segment)) {
            destination.copy_from_slice(payload);
        }
    }

    /// FNV-1a
    fn hash(&self, segment: &[u8]) -> u32 {
        self.payloads(segment)
            .flatten()
            .fold(0x811c9dc5, |hash, byte| (hash ^ *byte as u32).wrapping_mul(0x01000193))
    }
}
