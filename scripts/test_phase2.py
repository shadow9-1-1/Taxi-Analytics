"""Integration checks of partitioning, empty ranks, reductions and invalid inputs."""
import argparse
from pathlib import Path
import struct
import tempfile
from phase2 import execute, parse, verify

parser=argparse.ArgumentParser()
parser.add_argument('--mpiexec',default=r'C:\Program Files\Microsoft MPI\Bin\mpiexec.exe')
parser.add_argument('--mpi',default='build/taxi-mpi.exe')
parser.add_argument('--serial',default='build/taxi.exe')
args=parser.parse_args()
checks=0
with tempfile.TemporaryDirectory(prefix='taxi-mpi-tests-') as tmp:
    path=Path(tmp)/'trips.bin'
    for n in [1,7,49]:
        path.write_bytes(b''.join(struct.pack('<5d2i',40.71+i*.0001,-74.0,40.76,-73.96,2.4,i%24,300+i) for i in range(n)))
        _,expected=parse(execute([args.serial,path,'serial',1,'static',1])[0])
        for p in [1,2,4,8]:
            for mode in ['collective','blocking','overlap']:
                logs,table=parse(execute([args.mpiexec,'-n',p,args.mpi,path,mode,1],timeout=45)[0])
                verify(logs,table,expected); checks+=1
    for content in [b'',b'incomplete',struct.pack('<5d2i',40.7,-74,40.8,-73.9,1,24,100)]:
        path.write_bytes(content)
        import subprocess
        result=subprocess.run([args.mpiexec,'-n','2',args.mpi,str(path),'collective','1'],capture_output=True,timeout=30)
        if result.returncode==0: raise AssertionError('malformed input accepted')
        checks+=1
print(f'{checks} MPI integration cases passed.')
