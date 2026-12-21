"""Run only the large Demucs session in a short-lived process.

One stereo float32 block in, six mono float32 stems out. No paths or model
instructions come from an uploaded file. EOF releases the model and ONNX arena.
"""
from pathlib import Path
import sys

import numpy as np
import onnxruntime as ort

BLOCK=343980


def main():
    options=ort.SessionOptions()
    options.intra_op_num_threads=6
    options.add_session_config_entry('session.intra_op.allow_spinning','0')
    path=Path(__file__).resolve().parent/'models'/'htdemucs_6s.onnx'
    model=ort.InferenceSession(str(path),options,providers=['CPUExecutionProvider'])
    while raw:=sys.stdin.buffer.read(2*BLOCK*4):
        if len(raw)!=2*BLOCK*4:break
        block=np.frombuffer(raw,dtype='<f4').reshape(1,2,BLOCK)
        stems=model.run(['stems'],{'mix':block})[0][0].mean(axis=1)
        sys.stdout.buffer.write(stems.astype('<f4',copy=False).tobytes())
        sys.stdout.buffer.flush()


if __name__=='__main__':
    main()
