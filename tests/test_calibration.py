import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from pycozmo import event, protocol_encoder as protocol
from cozmonaute.calibration import (CameraCalibration, CalibrationReadError, NvReadRecord,
                                   camera_read_packet, read_camera_entry, read_camera_records, select_camera_entry)


def calibration(skew=0):
    return CameraCalibration(320, 240, 500., 600., 160., 120., skew, (0.,)*8)


class Transport(event.Dispatcher):
    CONNECTED = state = 3

    def __init__(self, reply):
        super().__init__(); self.reply = reply; self.sent = []

    def send(self, packet):
        self.sent.append(packet)
        self.reply(self)

    def respond(self, **kwargs):
        packet = protocol.NvStorageOpResult(tag=0x80000001, length=56, data=calibration().to_bytes(), **kwargs)
        self.dispatch(protocol.NvStorageOpResult, self, packet)


class CalibrationTests(unittest.TestCase):
    def test_wire_layout_offsets_and_round_trip(self):
        data = calibration().to_bytes()
        self.assertEqual(len(data), 56)
        self.assertEqual(struct.unpack_from('<HH', data, 20), (240, 320))
        self.assertEqual(struct.unpack_from('<f', data, 8)[0], 160)
        self.assertEqual(CameraCalibration.from_bytes(data).to_bytes(), data)

    def test_normalized_skew_matrix_and_inverse(self):
        value = calibration(.25)
        self.assertEqual(value.matrix(), [[500., 125., 160.], [0, 600., 120.], [0, 0, 1]])
        inverse = value.inverse_matrix()
        pixel = [185, 0, 1]
        result = [sum(a*b for a,b in zip(row,pixel)) for row in inverse]
        self.assertAlmostEqual(result[0], .1); self.assertAlmostEqual(result[1], -.2)
        with self.assertRaisesRegex(ValueError, 'skew'):
            value.marker_document()

    def test_invalid_size_nonfinite_focals_and_dimensions(self):
        for data in (b'', calibration().to_bytes()[:-1], calibration().to_bytes()+b'!'):
            with self.assertRaises(ValueError): CameraCalibration.from_bytes(data)
        for offset, fmt, value in [(0,'f',0),(4,'f',-1),(8,'f',float('nan')),
                                   (16,'f',float('inf')),(20,'H',0),(22,'H',9000)]:
            data=bytearray(calibration().to_bytes());struct.pack_into('<'+fmt,data,offset,value)
            with self.assertRaises(ValueError): CameraCalibration.from_bytes(data)
        for focal in (True,10**1000,1e-50):
            with self.assertRaises(ValueError):
                CameraCalibration(320,240,focal,600.,160.,120.,0.,(0.,)*8)

    def test_request_is_only_read_of_fixed_entry(self):
        packet=camera_read_packet()
        self.assertEqual((packet.id,packet.tag.value,packet.op.value,packet.length,packet.unknown),
                         (0x81,0x80000001,0,1,0))
        self.assertFalse(packet.data)

    def test_response_during_send_and_handler_cleanup(self):
        connection=Transport(lambda c:c.respond())
        self.assertEqual(read_camera_entry(connection),calibration().to_bytes())
        self.assertEqual(len(connection.sent),1)
        self.assertFalse(connection.dispatch_handlers[protocol.NvStorageOpResult])

    def test_scheduled_response_then_success_and_unrelated_packet_ignored(self):
        def reply(c):
            c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(tag=0x80000000))
            c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(tag=0x80000001,result=1))
            c.respond()
        self.assertEqual(read_camera_entry(Transport(reply)),calibration().to_bytes())

    def test_failure_and_timeout_remove_handler_and_allow_next_read(self):
        connection=Transport(lambda c:c.respond(result=-1))
        with self.assertRaisesRegex(CalibrationReadError,'-1'):read_camera_entry(connection)
        connection.reply=lambda c:None
        with self.assertRaisesRegex(CalibrationReadError,'timed out'):read_camera_entry(connection,.01)
        self.assertFalse(connection.dispatch_handlers[protocol.NvStorageOpResult])
        connection.reply=lambda c:c.respond()
        self.assertEqual(len(read_camera_entry(connection)),56)

    def test_more_and_wrong_length_are_not_mistaken_for_complete_calibration(self):
        for result, length, data in [(3,0,calibration().to_bytes()),(0,56,b'\0'*55)]:
            def reply(c):
                packet=protocol.NvStorageOpResult(tag=0x80000001,op=0,
                                                  result=result,length=length,data=data)
                c.dispatch(protocol.NvStorageOpResult,c,packet)
            connection=Transport(reply)
            with self.assertRaises(CalibrationReadError):read_camera_entry(connection,.01)
            self.assertFalse(connection.dispatch_handlers[protocol.NvStorageOpResult])

    def test_parallel_read_and_foreign_sender_do_not_consume_the_reply(self):
        def reply(c):
            with self.assertRaisesRegex(CalibrationReadError,'already pending'):
                read_camera_entry(c)
            packet=protocol.NvStorageOpResult(tag=0x80000001,length=56,data=calibration().to_bytes())
            c.dispatch(protocol.NvStorageOpResult,object(),packet)
            c.respond()
        connection=Transport(reply)
        self.assertEqual(read_camera_entry(connection),calibration().to_bytes())
        self.assertEqual(len(connection.sent),1)

    def test_disconnect_during_reply_and_bad_timeout_are_rejected(self):
        def reply(c):
            c.respond();c.state=0
        connection=Transport(reply)
        with self.assertRaisesRegex(CalibrationReadError,'disconnected'):
            read_camera_entry(connection)
        connection.state=connection.CONNECTED
        for timeout in (True,-1,float('inf'),float('nan')):
            with self.assertRaises(ValueError):read_camera_entry(connection,timeout)

    def test_more_record_waits_for_empty_terminal_reply_and_preserves_opaque_field(self):
        def reply(c):
            for result,field,data in [(3,0,calibration().to_bytes()),(0,1,b'')]:
                c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(
                    tag=0x80000001,result=result,length=field,data=data))
        records=read_camera_records(Transport(reply))
        self.assertEqual([r.length_field for r in records],[0,1])
        self.assertEqual(select_camera_entry(records),calibration().to_bytes())
        self.assertEqual(records[0].metadata()['data_length'],56)

    def test_complete_reply_does_not_treat_auxiliary_field_as_a_byte_count(self):
        for field in (0,-1,2**31-1):
            def reply(c):
                c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(
                    tag=0x80000001,length=field,data=calibration().to_bytes()))
            self.assertEqual(read_camera_entry(Transport(reply)),calibration().to_bytes())

    def test_observed_record_shapes_with_synthetic_completion_stay_ambiguous(self):
        # Only shapes came from hardware; bytes and the terminal reply are synthetic.
        shapes=[(17,4),(5,4),(6,4),(7,4),(0,56),(3,4),(2,24),(1,36),(4,24),(15,92)]
        def reply(c):
            for field,size in shapes:
                c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(
                    tag=0x80000001,result=3,length=field,data=b'\0'*size))
            c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(tag=0x80000001))
        records=read_camera_records(Transport(reply))
        self.assertEqual([(r.length_field,len(r.data)) for r in records[:-1]],shapes)
        with self.assertRaisesRegex(CalibrationReadError,'unambiguous'):
            select_camera_entry(records)

    def test_multiple_parts_are_not_guessed_as_one_56_byte_record(self):
        records=(NvReadRecord(3,0,b'\0'*28),NvReadRecord(0,1,b'\0'*28))
        with self.assertRaises(CalibrationReadError):select_camera_entry(records)

    def test_stream_limits_and_negative_termination_keep_bounded_failure_evidence(self):
        for series in [[(3,0,b'\0'*1025)],[(3,i,b'\0'*1024) for i in range(5)],
                       [(1,0,b'')]*33,[(3,0,b'part'),(-1,1,b'')]]:
            def reply(c):
                for result,field,data in series:
                    c.dispatch(protocol.NvStorageOpResult,c,protocol.NvStorageOpResult(
                        tag=0x80000001,result=result,length=field,data=data))
            connection=Transport(reply)
            with self.assertRaises(CalibrationReadError) as caught:read_camera_records(connection,.01)
            self.assertLessEqual(len(caught.exception.records),32)
            self.assertLessEqual(sum(len(r.data) for r in caught.exception.records),4096)
            self.assertFalse(connection.dispatch_handlers[protocol.NvStorageOpResult])

    def test_replay_rejects_bad_intermediate_status_and_unbounded_input(self):
        for records in [(NvReadRecord(0,0,b''),NvReadRecord(0,1,calibration().to_bytes())),
                        (NvReadRecord(1,0,b'partial'),NvReadRecord(0,1,calibration().to_bytes()))]:
            with self.assertRaisesRegex(CalibrationReadError,'intermediate'):select_camera_entry(records)
        with self.assertRaises(ValueError):select_camera_entry([NvReadRecord(1,0,b'')]*33)
        with self.assertRaises(ValueError):NvReadRecord(0,0,b'\0'*1025)

    @staticmethod
    def observed_shape_entry():
        # Synthetic values: five finite terms, then zero, huge and +inf tails.
        head=struct.pack('<5fHH5f',290.,289.,161.,121.,0.,240,320,-.01,.3,.001,-.0002,-1.5)
        return head+struct.pack('<f',0.)+bytes.fromhex('2c6b7359')+bytes.fromhex('0000807f')

    def test_engine_body_version_rule_zeroes_or_keeps_distortion(self):
        data=self.observed_shape_entry()
        with self.assertRaisesRegex(ValueError,'coefficient'):CameraCalibration.from_bytes(data)
        for version in (0,5,6):
            value,ignored=CameraCalibration.from_robot_entry(data,version)
            self.assertTrue(ignored)
            self.assertEqual(value.distortion,(0.,)*8)
            self.assertEqual((value.width,value.height,value.fx,value.cx),(320,240,290.,161.))
            self.assertEqual(len(value.marker_document()['distortion']),8)
        with self.assertRaisesRegex(ValueError,'coefficient'):CameraCalibration.from_robot_entry(data,7)
        finite=calibration().to_bytes()
        self.assertEqual(CameraCalibration.from_robot_entry(finite,7),(CameraCalibration.from_bytes(finite),False))
        for version in (True,-1,2**32,'5',5.):
            with self.assertRaises(ValueError):CameraCalibration.from_robot_entry(finite,version)
        with self.assertRaises(ValueError):CameraCalibration.from_robot_entry(data[:-1],5)

    def test_cli_exports_existing_marker_calibration_schema(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'input.bin').write_bytes(calibration().to_bytes())
            subprocess.run([sys.executable,'-m','cozmonaute.calibration','--input',str(root/'input.bin'),
                            '--output',str(root/'output.json')],check=True,capture_output=True)
            result=json.loads((root/'output.json').read_text())
            self.assertEqual(result,calibration().marker_document())
            self.assertEqual(set(result),{'image_size','camera_matrix','distortion'})

    def test_native_json_round_trip_accepts_optional_vector_and_ignores_unrelated_keys(self):
        document=calibration(.25).native_document()
        document['unrelated']='ignored'
        value=CameraCalibration.from_native_document(document)
        self.assertEqual(value.matrix(),calibration(.25).matrix())
        self.assertNotIn('unrelated',value.native_document())
        self.assertEqual(value.to_bytes(),calibration(.25).to_bytes())
        del document['distortionCoeffs']
        value=CameraCalibration.from_native_document(document)
        self.assertEqual(value.distortion,())
        with self.assertRaisesRegex(ValueError,'eight'):value.to_bytes()

    def test_native_json_vector_shapes_have_explicit_codec_and_pnp_limits(self):
        for count in (0,3,4,5,8,12,14,64):
            document=calibration().native_document();document['distortionCoeffs']=[0.]*count
            value=CameraCalibration.from_native_document(document)
            self.assertEqual(len(value.distortion),count)
            if count in (0,4,5,8,12,14):
                self.assertEqual(len(value.marker_document()['distortion']),count)
            else:
                with self.assertRaises(ValueError):value.marker_document()
        document['distortionCoeffs']=[0.]*65
        with self.assertRaises(ValueError):CameraCalibration.from_native_document(document)

    def test_native_json_invalid_document_does_not_mutate_an_existing_model(self):
        value=calibration();original=value.native_document()
        documents=[{},None,{**original,'nrows':True},{**original,'distortionCoeffs':None},
                   {**original,'distortionCoeffs':['0']},{**original,'focalLength_x':float('nan')}]
        for document in documents:
            with self.assertRaises(ValueError):CameraCalibration.from_native_document(document)
            self.assertEqual(value.native_document(),original)

    def test_cli_reads_native_json_and_rejects_skew_before_creating_output(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'camera.json';target=root/'pnp.json'
            source.write_text(json.dumps(calibration().native_document()))
            command=[sys.executable,'-m','cozmonaute.calibration','--input-format','native-json',
                     '--input',str(source),'--output',str(target)]
            subprocess.run(command,check=True,capture_output=True)
            self.assertEqual(json.loads(target.read_text()),calibration().marker_document())
            source.write_text(json.dumps(calibration(.25).native_document()));target.unlink()
            result=subprocess.run(command,capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse(target.exists())

    def test_decoded_export_is_usable_by_metric_marker_pose_solver(self):
        import cv2
        import numpy as np
        from cozmonaute.markers import square_pose_candidates
        value=CameraCalibration.from_bytes(calibration().to_bytes())
        points=np.array([[-12.5,12.5,0],[12.5,12.5,0],[12.5,-12.5,0],[-12.5,-12.5,0]])
        corners=cv2.projectPoints(points,np.array([np.pi,0.,0.]),np.array([0.,0.,300.]),
                                 np.array(value.matrix()),np.zeros(8))[0][:,0,:]
        poses=square_pose_candidates(corners,25,value.marker_document(),(320,240))['candidates']
        self.assertTrue(poses)
        self.assertTrue(any(np.linalg.norm(np.array(p['translation_mm'])-[0,0,300])<1e-4 for p in poses))


if __name__ == '__main__':
    unittest.main()
