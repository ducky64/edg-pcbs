use bilge::prelude::*;

#[allow(dead_code)]
#[repr(u16)]
pub(crate) enum RegisterAddress {
    PowerOnOff = 0x0000,
    Status = 0x0002,
    CommandId = 0x0004,
    DataLength = 0x0006, // in 16-bit words
    Data0 = 0x0008,      // first of 16 data registers
}

#[bitsize(16)]
#[derive(FromBits, Clone, Copy)]
pub(crate) struct StatusStruct {
    pub(crate) busy: bool,
    pub(crate) boot_mode: bool, // expected to be set
    pub(crate) booted: bool,
    _reserved: u5,
    pub(crate) error_code: u8, // two's complement, zero is success
}

#[bitsize(2)]
#[derive(FromBits, Clone, Copy)]
pub(crate) enum CommandType {
    Get = 0b00,
    Set = 0b01,
    Run = 0b10,
    Reserved = 0b11,
}

#[bitsize(4)]
#[derive(FromBits, Clone, Copy)]
pub(crate) enum Module {
    Agc = 1,
    Sys = 2,
    Vid = 3,
    Oem = 8,
    Rad = 14,
    #[fallback]
    Reserved,
}

#[bitsize(16)]
#[derive(FromBits, Clone, Copy)]
pub(crate) struct CommandIdStruct {
    pub(crate) command_type: CommandType,
    pub(crate) command: u6,
    pub(crate) module: Module,
    _reserved: u2,
    pub(crate) protected: bool, // required for OEM and RAD
    _reserved: u1,
}

/// Commands, as the module and the command base from the software interface description document
#[derive(Clone, Copy)]
pub(crate) enum Command {
    AgcEnable,
    AgcPolicy,
    SysSerial,
    SysFfcStatus,
    VidPcolorLut,
    VidOutputFormat,
    OemPartNumber,
    OemSoftwareVersion,
    OemGpioMode,
    RadTlinearEnable,
}

impl Command {
    fn base(&self) -> (Module, u8) {
        match self {
            Command::AgcEnable => (Module::Agc, 0x00),
            Command::AgcPolicy => (Module::Agc, 0x04),
            Command::SysSerial => (Module::Sys, 0x08),
            Command::SysFfcStatus => (Module::Sys, 0x44),
            Command::VidPcolorLut => (Module::Vid, 0x04),
            Command::VidOutputFormat => (Module::Vid, 0x30),
            Command::OemPartNumber => (Module::Oem, 0x1c),
            Command::OemSoftwareVersion => (Module::Oem, 0x20),
            Command::OemGpioMode => (Module::Oem, 0x54),
            Command::RadTlinearEnable => (Module::Rad, 0xc0),
        }
    }

    pub(crate) fn id(&self, command_type: CommandType) -> CommandIdStruct {
        let (module, base) = self.base();
        let protected = matches!(module, Module::Oem | Module::Rad);
        CommandIdStruct::new(command_type, u6::new(base >> 2), module, protected)
    }
}

/// OEM GPIO mode that outputs VSYNC on GPIO3
pub(crate) const GPIO_MODE_VSYNC: u32 = 5;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "defmt", derive(defmt::Format))]
pub enum VideoMode {
    /// 14-bit raw data
    Raw14,
    /// 16-bit data linear in temperature, radiometric devices (2.5, 3.5) only
    Tlinear,
    /// 8-bit linear histogram stretch
    AgcLinear,
    /// 8-bit histogram equalization
    AgcHeq,
}

/// Video data format, with discriminants of the VID output format command
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "defmt", derive(defmt::Format))]
pub enum VideoFormat {
    /// Big-endian 16 bits per pixel, AGC modes only use the low byte
    Grey14 = 7,
    /// 24 bits per pixel, red first, AGC modes only
    Rgb888 = 3,
}

impl VideoFormat {
    pub const fn bytes_per_pixel(&self) -> usize {
        match self {
            VideoFormat::Grey14 => 2,
            VideoFormat::Rgb888 => 3,
        }
    }
}

/// Built-in color palettes for [`VideoFormat::Rgb888`]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "defmt", derive(defmt::Format))]
pub enum PcolorLut {
    Wheel6 = 0,
    Fusion = 1,
    Rainbow = 2,
    Globow = 3,
    Sepia = 4,
    Color = 5,
    IceFire = 6,
    Rain = 7,
    User = 8,
}

/// First word of each video packet
#[bitsize(16)]
#[derive(FromBits, Clone, Copy)]
pub(crate) struct PacketIdStruct {
    pub(crate) number: u12,
    pub(crate) segment: u3, // Lepton 3 only, and only valid in packet 20
    _reserved: u1,
}

impl PacketIdStruct {
    /// Discard packets have the top nibble of the packet number set
    pub(crate) fn is_discard(&self) -> bool {
        self.number().value() >= 0xf00
    }
}
