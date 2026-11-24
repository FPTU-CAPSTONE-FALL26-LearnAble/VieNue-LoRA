import wave
import struct


def validate(path):
    if not 44 < path.stat().st_size <= 32 * 1024**2:
        raise ValueError("Audio size exceeds the backend contract")
    with path.open("rb") as stream:
        header = stream.read(12)
        if header[:4] != b"RIFF" or header[8:] != b"WAVE" or struct.unpack("<I", header[4:8])[0] != path.stat().st_size - 8:
            raise ValueError("Expected a finalized RIFF/WAVE file")
        fmt, data, rate, align, data_size = False, False, 0, 0, 0
        while stream.tell() < path.stat().st_size:
            chunk = stream.read(8)
            if len(chunk) != 8:
                raise ValueError("Invalid WAV chunk")
            name, size = struct.unpack("<4sI", chunk)
            if stream.tell() + size + (size & 1) > path.stat().st_size:
                raise ValueError("Truncated WAV chunk")
            if name == b"fmt ":
                if fmt or size < 16:
                    raise ValueError("Duplicate/invalid format chunk")
                encoding, channels, rate, byte_rate, align, width = struct.unpack("<HHIIHH", stream.read(16))
                if encoding != 1 or channels not in (1, 2) or width != 16 or not 8000 <= rate <= 48000 or align != channels * 2 or byte_rate != rate * align:
                    raise ValueError("Unsupported WAV format")
                stream.seek(size - 16, 1)
                fmt = True
            elif name == b"data":
                if not fmt or data or size <= 0 or size % align:
                    raise ValueError("Invalid audio data chunk")
                data, data_size = True, size
                stream.seek(size, 1)
            else:
                stream.seek(size, 1)
            stream.seek(size & 1, 1)
        if not fmt or not data:
            raise ValueError("Missing WAV format or audio")
    with wave.open(str(path), "rb") as audio:
        channels, rate, width, frames = audio.getnchannels(), audio.getframerate(), audio.getsampwidth(), audio.getnframes()
        if channels not in (1, 2) or not 8000 <= rate <= 48000 or width != 2 or frames <= 0 or audio.getcomptype() != "NONE":
            raise ValueError("Expected nonempty PCM16 WAV, mono/stereo at 8–48 kHz")
        if len(audio.readframes(frames)) != frames * channels * width:
            raise ValueError("Truncated WAV")
        return frames / rate
