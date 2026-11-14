"""Independent codec and bounded read of the camera calibration entry.

The entry is 5 float32, rows/columns uint16, then 8 float32.
The reader collects NV_MORE until a terminal reply; its request value follows
the pinned PyCozmo example. One 56-byte NV_OKAY read was observed on firmware
2381; optical accuracy is not validated.
No write, erase, motor initialization or camera recalibration is implemented.
"""
from dataclasses import dataclass
import hashlib
import math
import struct

from .nv_storage import (CAMERA_TAG, NvReadError, NvReadRecord, read_nv_records,
                         read_packet, single_record)


LAYOUT = struct.Struct('<5fHH8f')
# Distortion coefficients are ignored when the body hardware version is <= 6.
MAX_BODY_HW_IGNORING_DISTORTION = 6


@dataclass(frozen=True)
class CameraCalibration:
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    skew: float
    distortion: tuple

    def __post_init__(self):
        if any(type(n) is not int or not 1 <= n <= 8192 for n in (self.width, self.height)):
            raise ValueError('Invalid calibration resolution')
        values = (self.fx, self.fy, self.cx, self.cy, self.skew)
        if not isinstance(self.distortion, tuple) or len(self.distortion) > 64:
            raise ValueError('Expected at most 64 distortion coefficients')
        if any(type(n) not in (int, float) or abs(n) > 1e6 or not math.isfinite(n)
               for n in (*values, *self.distortion)):
            raise ValueError('Invalid calibration coefficient')
        if any(struct.unpack('<f',struct.pack('<f',n))[0] <= 0 for n in (self.fx,self.fy)):
            raise ValueError('Focal lengths must be positive')

    @classmethod
    def from_bytes(cls, data):
        if not isinstance(data, (bytes, bytearray)) or len(data) != LAYOUT.size:
            raise ValueError('Expected exactly 56 calibration bytes')
        fx, fy, cx, cy, skew, rows, columns, *distortion = LAYOUT.unpack(data)
        return cls(columns, rows, fx, fy, cx, cy, skew, tuple(distortion))

    @classmethod
    def from_robot_entry(cls, data, body_hw_version):
        """Decode an NV camera entry with the body-version rule.

        The eight coefficients are zeroed when the BodyInfo hardware version
        is at most 6.
        Returns (calibration, coefficients_ignored). Above 6 the strict codec
        applies unchanged, so non-finite coefficients remain an error.
        """
        if type(body_hw_version) is not int or not 0 <= body_hw_version < 2**32:
            raise ValueError('Invalid body hardware version')
        if not isinstance(data, (bytes, bytearray)) or len(data) != LAYOUT.size:
            raise ValueError('Expected exactly 56 calibration bytes')
        if body_hw_version > MAX_BODY_HW_IGNORING_DISTORTION:
            return cls.from_bytes(data), False
        fx, fy, cx, cy, skew, rows, columns, *_ = LAYOUT.unpack(data)
        return cls(columns, rows, fx, fy, cx, cy, skew, (0.0,)*8), True

    def to_bytes(self):
        """Serialize locally; this method performs no transport operation."""
        if len(self.distortion) != 8:
            raise ValueError('The 56-byte message requires eight distortion coefficients')
        return LAYOUT.pack(self.fx, self.fy, self.cx, self.cy, self.skew,
                           self.height, self.width, *self.distortion)

    @classmethod
    def from_native_document(cls, document):
        """Decode the native JSON field names with explicit project bounds.

        Seven scalar fields are required. The optional vector defaults to
        empty; unrelated keys are ignored. Validation constructs a new value
        and never leaves an existing camera model partially modified.
        """
        required={'nrows','ncols','focalLength_x','focalLength_y','center_x','center_y','skew'}
        if not isinstance(document,dict) or not required <= document.keys():
            raise ValueError('Native camera JSON lacks required fields')
        distortion=document.get('distortionCoeffs',[])
        if not isinstance(distortion,list) or len(distortion)>64:
            raise ValueError('Native distortion coefficients must be an array of at most 64 values')
        return cls(document['ncols'],document['nrows'],document['focalLength_x'],document['focalLength_y'],
                   document['center_x'],document['center_y'],document['skew'],tuple(distortion))

    def native_document(self):
        return {'nrows':self.height,'ncols':self.width,'focalLength_x':self.fx,'focalLength_y':self.fy,
                'center_x':self.cx,'center_y':self.cy,'skew':self.skew,
                'distortionCoeffs':list(self.distortion)}

    def matrix(self):
        # The native getter multiplies its normalized skew by focal length x.
        return [[self.fx, self.fx*self.skew, self.cx],
                [0, self.fy, self.cy], [0, 0, 1]]

    def inverse_matrix(self):
        return [[1/self.fx, -self.skew/self.fy, self.skew*self.cy/self.fy-self.cx/self.fx],
                [0, 1/self.fy, -self.cy/self.fy], [0, 0, 1]]

    def marker_document(self):
        """Export the existing PnP input schema without discarding skew."""
        if self.skew != 0:
            raise ValueError('The marker pipeline requires zero skew; transform pixels explicitly first')
        if len(self.distortion) not in (0,4,5,8,12,14):
            raise ValueError('The marker pipeline does not support this distortion vector length')
        return {'image_size': [self.width, self.height], 'camera_matrix': self.matrix(),
                'distortion': list(self.distortion)}


class CalibrationReadError(NvReadError):
    pass


def camera_read_packet():
    return read_packet(CAMERA_TAG)


def read_camera_records(connection, timeout=5):
    """Collect a bounded camera-entry READ stream through its NV_OKAY reply.

    See nv_storage.read_nv_records: no transaction ID, one reader per
    connection, NV_MORE and empty NV_SCHEDULED intermediate, opaque length
    field, at most 32 replies, 1024 bytes per reply and 4096 total bytes.
    """
    return read_nv_records(connection, CAMERA_TAG, timeout, CalibrationReadError)


def select_camera_entry(records):
    """Accept one complete, unambiguous 56-byte record; never concatenate parts.

    These conditions do not establish optical accuracy or transaction identity.
    """
    return single_record(records, LAYOUT.size, CalibrationReadError, 'Camera')


def read_camera_entry(connection, timeout=5):
    return select_camera_entry(read_camera_records(connection,timeout))


def main():
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--input-format',choices=('binary','native-json'),default='binary')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    with args.input.open('rb') as stream:
        data = stream.read((8192 if args.input_format=='native-json' else LAYOUT.size)+1)
    if args.input_format=='native-json':
        if len(data)>8192:
            raise ValueError('Camera JSON is too large')
        calibration=CameraCalibration.from_native_document(json.loads(data))
    else:
        calibration = CameraCalibration.from_bytes(data)
    document = calibration.marker_document()
    with args.output.open('x') as stream:
        json.dump(document, stream, indent=2)
        stream.write('\n')
    print('Calibration decoded; input SHA-256 ' + hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    main()
