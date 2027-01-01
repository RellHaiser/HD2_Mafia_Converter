"""Reading and writing of little-endian binary data, shared by all formats."""
import struct


class ConversionError(Exception):
    """The file cannot be converted; the message says why."""


class AlreadyMafia(ConversionError):
    """The file is in Mafia's format already."""


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, fmt):
        """One value, or a tuple for a format with several."""
        size = struct.calcsize("<" + fmt)
        if self.pos + size > len(self.data):
            raise ConversionError("the file ends too early (at 0x%x)" % self.pos)
        values = struct.unpack_from("<" + fmt, self.data, self.pos)
        self.pos += size
        return values[0] if len(values) == 1 else values

    def raw(self, size):
        if size < 0 or self.pos + size > len(self.data):
            raise ConversionError("the file ends too early (at 0x%x)" % self.pos)
        self.pos += size
        return self.data[self.pos - size:self.pos]

    def string(self):
        """A length byte and that many characters, as bytes."""
        return self.raw(self.take("B"))

    def header(self, magic, hd2_version, mafia_version):
        """Checks the header; returns the time stamp."""
        if self.raw(4) != magic + b"\0":
            raise ConversionError("not a .%s file" % magic.decode().lower())
        version = self.take("H")
        if version == mafia_version:
            raise AlreadyMafia("already in Mafia's format (version %d)" % version)
        if version != hd2_version:
            raise ConversionError("version %d, not Hidden & Dangerous 2's %d" % (version, hd2_version))
        return self.raw(8)


def pack_string(text):
    return bytes([len(text)]) + text


def drop_w(data):
    """Vectors of 4 floats to vectors of 3 (also boxes: two vectors)."""
    return b"".join([data[i:i + 12] for i in range(0, len(data), 16)])


def pack_bound(bound):
    """A box and its sphere: the box's vectors lose their fourth float, the sphere stays."""
    return drop_w(bound[:32]) + bound[32:48]
