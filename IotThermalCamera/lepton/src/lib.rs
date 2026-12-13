#![doc = include_str!("../README.md")]
#![no_std]

mod registers;
use registers::*;
pub use registers::{PcolorLut, VideoFormat, VideoMode};
mod transport;
pub use transport::*;
mod vospi;
pub use vospi::*;

use embedded_hal_async::delay::DelayNs;
use embedded_hal_async::i2c::I2c;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "defmt", derive(defmt::Format))]
pub enum CommandError<TransportError> {
    Transport(TransportError),
    /// The device rejected the command, with the error code from the status register
    Device(i8),
    /// The device stayed busy
    Timeout,
}

impl<TransportError> From<TransportError> for CommandError<TransportError> {
    fn from(err: TransportError) -> Self {
        CommandError::Transport(err)
    }
}

/// Command and control interface
pub struct Lepton<TransportType, DelayType>
where
    TransportType: Transport,
    DelayType: DelayNs,
{
    transport: TransportType,
    delay: DelayType,
}

impl<I2cType, DelayType> Lepton<I2cTransport<I2cType>, DelayType>
where
    I2cType: I2c,
    DelayType: DelayNs,
{
    const LEPTON_ADDRESS: u8 = 0x2A;

    /// Creates a device. Does not access the bus, which must wait until [`BOOT_DELAY_MS`] after reset.
    pub fn new_i2c(i2c: I2cType, delay: DelayType) -> Self {
        Self {
            transport: I2cTransport {
                i2c,
                address: Self::LEPTON_ADDRESS,
            },
            delay,
        }
    }
}

/// Minimum time from the release of reset to the first command
pub const BOOT_DELAY_MS: u32 = 950;

/// Minimum length of the reset pulse, 5000 cycles of the 25 MHz clock
pub const RESET_PULSE_US: u32 = 200;

impl<TransportType, DelayType> Lepton<TransportType, DelayType>
where
    TransportType: Transport,
    DelayType: DelayNs,
{
    const BUSY_POLLS: usize = 1000; // at 1 ms each

    /// Returns whether the device has booted and completed its initial flat field correction
    pub async fn is_ready(&mut self) -> Result<bool, CommandError<TransportType::Error>> {
        let status = self.read_status().await?;
        if !status.booted() || status.busy() || !status.boot_mode() {
            return Ok(false);
        }
        Ok(self.read_ffc_status().await? == 0)
    }

    /// Reads the flat field correction status: zero when ready, positive in progress, negative on error
    pub async fn read_ffc_status(&mut self) -> Result<i32, CommandError<TransportType::Error>> {
        let mut buffer = [0u8; 4];
        self.command_get(Command::SysFfcStatus, &mut buffer).await?;
        Ok(u32_from_words(buffer) as i32)
    }

    /// Reads the serial number
    pub async fn read_serial(&mut self) -> Result<u64, CommandError<TransportType::Error>> {
        let mut buffer = [0u8; 8];
        self.command_get(Command::SysSerial, &mut buffer).await?;
        let [a, b, c, d, e, f, g, h] = buffer;
        let (low, high) = (u32_from_words([a, b, c, d]), u32_from_words([e, f, g, h]));
        Ok(((high as u64) << 32) | low as u64)
    }

    /// Reads the part number, as ASCII padded with zeros, eg 500-0771-01
    pub async fn read_part_number(&mut self) -> Result<[u8; 16], CommandError<TransportType::Error>> {
        let mut buffer = [0u8; 16];
        self.command_get(Command::OemPartNumber, &mut buffer).await?;
        for word in buffer.as_chunks_mut::<2>().0 {
            word.swap(0, 1); // characters are in little-endian order
        }
        Ok(buffer)
    }

    /// Reads the raw software version, the first six bytes are significant
    pub async fn read_software_version(&mut self) -> Result<[u8; 8], CommandError<TransportType::Error>> {
        let mut buffer = [0u8; 8];
        self.command_get(Command::OemSoftwareVersion, &mut buffer).await?;
        Ok(buffer)
    }

    /// Enables the VSYNC output on GPIO3
    pub async fn enable_vsync(&mut self) -> Result<(), CommandError<TransportType::Error>> {
        self.command_set(Command::OemGpioMode, GPIO_MODE_VSYNC).await
    }

    /// Sets the processing of the video data. Video needs a [`LeptonVoSpi::resync`] afterwards.
    pub async fn config_video_mode(&mut self, mode: VideoMode) -> Result<(), CommandError<TransportType::Error>> {
        let tlinear = mode == VideoMode::Tlinear;
        match self.command_set(Command::RadTlinearEnable, tlinear as u32).await {
            Err(CommandError::Device(_)) if !tlinear => (), // not supported on non-radiometric devices, so already off
            result => result?,
        }

        let agc = matches!(mode, VideoMode::AgcLinear | VideoMode::AgcHeq);
        self.command_set(Command::AgcEnable, agc as u32).await?;
        if agc {
            let heq = mode == VideoMode::AgcHeq;
            self.command_set(Command::AgcPolicy, heq as u32).await?;
        }
        Ok(())
    }

    /// Sets the video data format, [`VideoFormat::Rgb888`] must be after an AGC [`VideoMode`].
    /// The palette is only used for RGB. Video needs a [`LeptonVoSpi::resync`] afterwards.
    pub async fn config_video_format(
        &mut self,
        format: VideoFormat,
        lut: PcolorLut,
    ) -> Result<(), CommandError<TransportType::Error>> {
        self.command_set(Command::VidOutputFormat, format as u32).await?;
        if format == VideoFormat::Rgb888 {
            self.command_set(Command::VidPcolorLut, lut as u32).await?;
        }
        Ok(())
    }

    async fn read_status(&mut self) -> Result<StatusStruct, TransportType::Error> {
        let status = self.transport.read_u16(RegisterAddress::Status as u16).await?;
        Ok(StatusStruct::from(status))
    }

    /// Waits for a command to complete, and returns its result
    async fn wait_command(&mut self) -> Result<(), CommandError<TransportType::Error>> {
        for _ in 0..Self::BUSY_POLLS {
            let status = self.read_status().await?;
            if !status.busy() {
                return match status.error_code() as i8 {
                    0 => Ok(()),
                    code => Err(CommandError::Device(code)),
                };
            }
            self.delay.delay_ms(1).await;
        }
        Err(CommandError::Timeout)
    }

    /// Runs a get command, filling the buffer which must be a whole number of words
    async fn command_get(
        &mut self,
        command: Command,
        buffer: &mut [u8],
    ) -> Result<(), CommandError<TransportType::Error>> {
        self.transport
            .write_u16(RegisterAddress::DataLength as u16, buffer.len() as u16 / 2)
            .await?;
        self.transport
            .write_u16(RegisterAddress::CommandId as u16, command.id(CommandType::Get).into())
            .await?;
        self.wait_command().await?;
        self.transport.read(RegisterAddress::Data0 as u16, buffer).await?;
        Ok(())
    }

    /// Runs a set command, all of the supported ones take a 32-bit value
    async fn command_set(&mut self, command: Command, value: u32) -> Result<(), CommandError<TransportType::Error>> {
        let data = u32_to_words(value);
        self.transport
            .write_u16(RegisterAddress::DataLength as u16, data.len() as u16 / 2)
            .await?;
        self.transport.write(RegisterAddress::Data0 as u16, &data).await?;
        self.transport
            .write_u16(RegisterAddress::CommandId as u16, command.id(CommandType::Set).into())
            .await?;
        self.wait_command().await
    }
}

/// Multi-word values are low word first, with each word big-endian
fn u32_from_words([a, b, c, d]: [u8; 4]) -> u32 {
    u32::from_be_bytes([c, d, a, b])
}

fn u32_to_words(value: u32) -> [u8; 4] {
    let [a, b, c, d] = value.to_be_bytes();
    [c, d, a, b]
}

#[cfg(test)]
mod tests;
