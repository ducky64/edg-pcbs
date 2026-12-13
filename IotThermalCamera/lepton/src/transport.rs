use embedded_hal_async::i2c::I2c;

/// Largest register write, the 16 data registers
const MAX_WRITE: usize = 32;

/// Transport layer for the command and control interface, with 16-bit register addresses.
/// The Lepton only supports I2C, this is separate to allow testing.
#[allow(async_fn_in_trait)]
pub trait Transport {
    type Error;
    /// Writes up to 32 bytes to consecutive registers
    async fn write(&mut self, addr: u16, data: &[u8]) -> Result<(), Self::Error>;
    async fn read(&mut self, addr: u16, buffer: &mut [u8]) -> Result<(), Self::Error>;

    async fn write_u16(&mut self, addr: u16, data: u16) -> Result<(), Self::Error> {
        self.write(addr, &data.to_be_bytes()).await
    }

    async fn read_u16(&mut self, addr: u16) -> Result<u16, Self::Error> {
        let mut buffer = [0u8; 2];
        self.read(addr, &mut buffer).await?;
        Ok(u16::from_be_bytes(buffer))
    }
}

pub struct I2cTransport<I2cType> {
    pub i2c: I2cType,
    pub address: u8,
}

impl<I2cType> Transport for I2cTransport<I2cType>
where
    I2cType: I2c,
{
    type Error = I2cType::Error;

    async fn write(&mut self, addr: u16, data: &[u8]) -> Result<(), I2cType::Error> {
        let mut buffer = [0u8; 2 + MAX_WRITE];
        buffer[..2].copy_from_slice(&addr.to_be_bytes());
        buffer[2..2 + data.len()].copy_from_slice(data);
        self.i2c.write(self.address, &buffer[..2 + data.len()]).await?;
        Ok(())
    }

    async fn read(&mut self, addr: u16, buffer: &mut [u8]) -> Result<(), I2cType::Error> {
        self.i2c.write_read(self.address, &addr.to_be_bytes(), buffer).await?;
        Ok(())
    }
}
