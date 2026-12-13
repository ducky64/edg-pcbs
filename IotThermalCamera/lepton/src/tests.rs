extern crate std;

use super::*;
use core::convert::Infallible;
use embassy_futures::block_on;
use embedded_hal::{digital, i2c, spi};
use std::{collections::VecDeque, vec, vec::Vec};

struct NoDelay;
impl DelayNs for NoDelay {
    async fn delay_ns(&mut self, _ns: u32) {}
}

/// Records writes as (address, data), and replies to reads from a queue
#[derive(Default)]
struct MockI2c {
    writes: Vec<Vec<u8>>,
    status: VecDeque<u16>, // zero when empty
    data: Vec<u8>,
}

impl i2c::ErrorType for &mut MockI2c {
    type Error = Infallible;
}

impl I2c for &mut MockI2c {
    async fn transaction(&mut self, address: u8, operations: &mut [i2c::Operation<'_>]) -> Result<(), Infallible> {
        assert_eq!(address, 0x2a);
        match operations {
            [i2c::Operation::Write(data)] => self.writes.push(data.to_vec()),
            [i2c::Operation::Write(register), i2c::Operation::Read(buffer)] => match register {
                [0x00, 0x02] => buffer.copy_from_slice(&self.status.pop_front().unwrap_or(0x0006).to_be_bytes()),
                [0x00, 0x08] => buffer.copy_from_slice(&self.data[..buffer.len()]),
                _ => panic!("unexpected register {register:?}"),
            },
            _ => panic!("unexpected transaction"),
        }
        Ok(())
    }
}

/// Expected bytes are from arduino-lepton
#[test]
fn set_command_bytes() {
    let mut i2c = MockI2c::default();
    block_on(Lepton::new_i2c(&mut i2c, NoDelay).enable_vsync()).unwrap();
    let expected: [&[u8]; 3] = [&[0, 6, 0, 2], &[0, 8, 0, 5, 0, 0], &[0, 4, 0x48, 0x55]];
    assert_eq!(i2c.writes, expected);
}

#[test]
fn video_config_bytes() {
    let mut i2c = MockI2c::default();
    let mut lepton = Lepton::new_i2c(&mut i2c, NoDelay);
    block_on(async {
        lepton.config_video_mode(VideoMode::AgcHeq).await.unwrap();
        lepton
            .config_video_format(VideoFormat::Rgb888, PcolorLut::Fusion)
            .await
            .unwrap();
    });
    let commands: Vec<_> = i2c
        .writes
        .chunks(3)
        .map(|w| (w[2][2..].to_vec(), w[1][2..].to_vec()))
        .collect();
    let expected = [
        (vec![0x4e, 0xc1], vec![0, 0, 0, 0]), // T-linear off
        (vec![0x01, 0x01], vec![0, 1, 0, 0]), // AGC on
        (vec![0x01, 0x05], vec![0, 1, 0, 0]), // HEQ
        (vec![0x03, 0x31], vec![0, 3, 0, 0]), // RGB888
        (vec![0x03, 0x05], vec![0, 1, 0, 0]), // Fusion
    ];
    assert_eq!(commands, expected);
}

#[test]
fn get_command_and_word_order() {
    let mut i2c = MockI2c {
        data: vec![1, 2, 3, 4, 5, 6, 7, 8],
        ..Default::default()
    };
    let serial = block_on(Lepton::new_i2c(&mut i2c, NoDelay).read_serial()).unwrap();
    assert_eq!(serial, 0x0708_0506_0304_0102);
    let expected: [&[u8]; 2] = [&[0, 6, 0, 4], &[0, 4, 0x02, 0x08]];
    assert_eq!(i2c.writes, expected);
}

#[test]
fn part_number_is_text() {
    let mut i2c = MockI2c {
        data: b"05-0701\x370-\x001\0\0\0\0".to_vec(),
        ..Default::default()
    };
    let part = block_on(Lepton::new_i2c(&mut i2c, NoDelay).read_part_number()).unwrap();
    assert_eq!(&part, b"500-0771-01\0\0\0\0\0");
    assert_eq!(i2c.writes[1], [0, 4, 0x48, 0x1c]);
}

#[test]
fn device_errors_and_timeout() {
    // busy, then -9 out of range
    let mut i2c = MockI2c {
        status: [0x0007, 0xf706].into(),
        ..Default::default()
    };
    let result = block_on(Lepton::new_i2c(&mut i2c, NoDelay).enable_vsync());
    assert_eq!(result, Err(CommandError::Device(-9)));

    let mut i2c = MockI2c {
        status: vec![0x0007; 5000].into(),
        ..Default::default()
    };
    let result = block_on(Lepton::new_i2c(&mut i2c, NoDelay).enable_vsync());
    assert_eq!(result, Err(CommandError::Timeout));
}

#[test]
fn tlinear_error_only_matters_if_requested() {
    let configure = |mode| {
        let mut i2c = MockI2c {
            status: [0xf706].into(),
            ..Default::default()
        };
        block_on(Lepton::new_i2c(&mut i2c, NoDelay).config_video_mode(mode))
    };
    assert_eq!(configure(VideoMode::AgcHeq), Ok(()));
    assert_eq!(configure(VideoMode::Tlinear), Err(CommandError::Device(-9)));
}

#[test]
fn readiness() {
    let ready = |status: u16, ffc: [u8; 4]| {
        let mut i2c = MockI2c {
            status: [status].into(),
            data: ffc.to_vec(),
            ..Default::default()
        };
        block_on(Lepton::new_i2c(&mut i2c, NoDelay).is_ready()).unwrap()
    };
    assert!(ready(0x0006, [0; 4]));
    assert!(!ready(0x0000, [0; 4])); // not booted
    assert!(!ready(0x0007, [0; 4])); // busy
    assert!(!ready(0x0004, [0; 4])); // wrong boot mode
    assert!(!ready(0x0006, [0, 1, 0, 0])); // correction in progress
}

struct MockSpi(VecDeque<u8>);

impl spi::ErrorType for MockSpi {
    type Error = Infallible;
}

impl embedded_hal_async::spi::SpiDevice for MockSpi {
    async fn transaction(&mut self, operations: &mut [spi::Operation<'_, u8>]) -> Result<(), Infallible> {
        for operation in operations {
            let spi::Operation::Read(buffer) = operation else {
                panic!("only reads expected")
            };
            buffer.fill_with(|| self.0.pop_front().unwrap_or(0xff)); // discard packets when out of data
        }
        Ok(())
    }
}

struct MockVsync;

impl digital::ErrorType for MockVsync {
    type Error = Infallible;
}

impl embedded_hal_async::digital::Wait for MockVsync {
    async fn wait_for_high(&mut self) -> Result<(), Infallible> {
        Ok(())
    }
    async fn wait_for_low(&mut self) -> Result<(), Infallible> {
        Ok(())
    }
    async fn wait_for_rising_edge(&mut self) -> Result<(), Infallible> {
        Ok(())
    }
    async fn wait_for_falling_edge(&mut self) -> Result<(), Infallible> {
        Ok(())
    }
    async fn wait_for_any_edge(&mut self) -> Result<(), Infallible> {
        Ok(())
    }
}

const FORMATS: [VideoFormat; 2] = [VideoFormat::Grey14, VideoFormat::Rgb888];

fn packet(format: VideoFormat, number: u16, segment: u8, fill: u8) -> Vec<u8> {
    let id = number | if number == 20 { (segment as u16) << 12 } else { 0 };
    let mut packet = vec![fill; 4 + 80 * format.bytes_per_pixel()];
    packet[..2].copy_from_slice(&id.to_be_bytes());
    packet
}

fn segment(format: VideoFormat, number: u8, fill: u8) -> Vec<u8> {
    (0..60)
        .flat_map(|packet_number| packet(format, packet_number, number, fill))
        .collect()
}

fn read(format: VideoFormat, data: Vec<u8>) -> Result<Vec<u8>, VoSpiError<Infallible>> {
    let mut buffer = vec![0; format.segment_len()];
    let mut video = LeptonVoSpi::new(MockSpi(data.into()), MockVsync, NoDelay, format);
    block_on(video.read_segment(&mut buffer)).map(|_| buffer)
}

#[test]
fn reads_segments() {
    for format in FORMATS {
        let expected = segment(format, 2, 0x55);
        assert_eq!(read(format, expected.clone()), Ok(expected));
    }
}

#[test]
fn skips_discard_packets_anywhere() {
    for format in FORMATS {
        let expected = segment(format, 1, 0x55);
        let mut data = Vec::new();
        for (index, packet) in expected.chunks(expected.len() / 60).enumerate() {
            if [0, 1, 20, 21, 59].contains(&index) {
                let mut discard = vec![0xff; packet.len()];
                discard[0] = 0x0f; // the upper bits vary
                data.extend(discard.repeat(3));
            }
            data.extend(packet);
        }
        assert_eq!(read(format, data), Ok(expected));
    }
}

#[test]
fn reports_lost_sync() {
    let format = VideoFormat::Grey14;
    assert_eq!(read(format, vec![]), Err(VoSpiError::NoVideo));

    let packet_len = format.segment_len() / 60;
    let late = segment(format, 1, 0)[5 * packet_len..].to_vec();
    assert_eq!(
        read(format, late),
        Err(VoSpiError::OutOfOrder {
            expected: 0,
            received: 5
        })
    );

    let mut missing = segment(format, 1, 0);
    missing.drain(30 * packet_len..31 * packet_len);
    assert_eq!(
        read(format, missing),
        Err(VoSpiError::OutOfOrder {
            expected: 30,
            received: 31
        })
    );
}

/// Pushes segments of (number, fill), returning completed frames
fn assemble(format: VideoFormat, segments: &[(u8, u8)]) -> (Vec<(Resolution, Vec<u8>)>, u32) {
    let mut assembler = FrameAssembler::new(format);
    let mut frame = vec![0; format.max_frame_len()];
    let mut frames = Vec::new();
    for (number, fill) in segments {
        if let Some(resolution) = assembler.push(&segment(format, *number, *fill), &mut frame) {
            frames.push((
                resolution,
                frame[..resolution.pixels() * format.bytes_per_pixel()].to_vec(),
            ));
        }
    }
    (frames, assembler.incomplete_frames())
}

fn lepton3_frame(format: VideoFormat, fills: [u8; 4]) -> (Resolution, Vec<u8>) {
    let quarter = format.max_frame_len() / 4;
    (
        Resolution::Lepton3,
        fills.iter().flat_map(|fill| vec![*fill; quarter]).collect(),
    )
}

#[test]
fn assembles_lepton3() {
    for format in FORMATS {
        let (frames, incomplete) = assemble(
            format,
            &[
                (0, 99),
                (1, 1),
                (2, 2),
                (3, 3),
                (4, 4),
                (0, 99),
                (0, 99),
                (1, 5),
                (2, 6),
                (3, 7),
                (4, 8),
            ],
        );
        assert_eq!(
            frames,
            [lepton3_frame(format, [1, 2, 3, 4]), lepton3_frame(format, [5, 6, 7, 8])]
        );
        assert_eq!(incomplete, 0);
    }
}

#[test]
fn starts_mid_frame_without_loss() {
    let format = VideoFormat::Rgb888;
    let (frames, incomplete) = assemble(format, &[(3, 9), (4, 9), (0, 9), (1, 1), (2, 2), (3, 3), (4, 4)]);
    assert_eq!(frames, [lepton3_frame(format, [1, 2, 3, 4])]);
    assert_eq!(incomplete, 0);
}

#[test]
fn drops_frames_with_missing_segments() {
    let format = VideoFormat::Rgb888;
    let (frames, incomplete) = assemble(
        format,
        &[(1, 9), (3, 9), (4, 9), (1, 9), (2, 9), (1, 1), (2, 2), (3, 3), (4, 4)],
    );
    assert_eq!(frames, [lepton3_frame(format, [1, 2, 3, 4])]);
    assert_eq!(incomplete, 2);
}

#[test]
fn detects_lepton2_and_skips_repeats() {
    for format in FORMATS {
        let mut segments = vec![(0, 0); 23];
        segments.extend([(0, 1), (0, 1), (0, 1), (0, 2), (0, 2), (0, 2), (0, 3)]);
        let (frames, _) = assemble(format, &segments);
        let expected = [1, 2, 3].map(|fill| (Resolution::Lepton2, vec![fill; 80 * 60 * format.bytes_per_pixel()]));
        assert_eq!(frames, expected);
    }
}
