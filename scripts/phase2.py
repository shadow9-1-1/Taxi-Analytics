"""Reproducible MPI experiments; writes only results/phase2 and plots/phase2."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import tempfile
import time

HEADER = 'hour,trips,metered_m,direct_m,seconds\n'
PROCESSES = [1, 2, 4, 8]


def machine_info():
    info = dict(cpu_model=platform.processor(), physical_cores=None)
    if os.name == 'nt':
        command = 'Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores | ConvertTo-Json -Compress'
        try:
            cpu = json.loads(subprocess.check_output(['powershell','-NoProfile','-Command',command],text=True))
            info.update(cpu_model=cpu['Name'],physical_cores=cpu['NumberOfCores'])
        except (OSError,subprocess.SubprocessError,ValueError,KeyError):
            pass
    try:
        info['compiler'] = subprocess.check_output(['g++','--version'],text=True).splitlines()[0]
    except (OSError,subprocess.SubprocessError):
        info['compiler'] = 'not available'
    return info


def save(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def execute(command, log=None, timeout=300):
    start = time.perf_counter()
    result = subprocess.run([str(x) for x in command], text=True, capture_output=True, timeout=timeout)
    wall = time.perf_counter() - start
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(result.stdout + ('\nSTDERR:\n' + result.stderr if result.stderr else ''))
    if result.returncode:
        raise RuntimeError(f'{command}:\n{result.stdout}\n{result.stderr}')
    return result.stdout, wall


def parse(raw):
    prefix, table = raw.split(HEADER)
    rows = list(csv.reader(io.StringIO(table)))
    if len(rows) != 24 or [int(r[0]) for r in rows] != list(range(24)):
        raise ValueError('expected exactly 24 hourly buckets')
    return list(csv.reader(io.StringIO(prefix))), rows


def verify(logs, table, expected):
    if table != expected:
        raise ValueError('hourly table differs from serial reference')
    checksum = sum(int(r[3]) + int(r[4]) for r in expected)
    for r in logs:
        if r[0] in ('warmup', 'trial') and int(r[-1]) != checksum:
            raise ValueError('trial checksum differs from reference')


def prefix_file(source, dest, rows):
    with source.open('rb') as src, dest.open('wb') as out:
        remaining = rows * 48
        while remaining:
            block = src.read(min(remaining, 8 * 1024 * 1024))
            if not block:
                raise ValueError('source shorter than requested prefix')
            out.write(block)
            remaining -= len(block)


def plots(summary, ping, overlap, folder):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    folder.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False})
    colors = {'100MB': '#b27833', '500MB': '#4977a2', 'full': '#008477'}
    for metric, label in [('speedup', 'Speedup vs current serial'), ('efficiency', 'Efficiency (speedup / processes)')]:
        fig, ax = plt.subplots(figsize=(7.5, 3.3), layout='constrained')
        for dataset, color in colors.items():
            rows = [r for r in summary if r['study'] == 'strong' and r['dataset'] == dataset and r['mode'] == 'collective']
            ax.plot([r['processes'] for r in rows], [r[metric] for r in rows], 'o-', color=color, label=f'MPI {dataset}')
        omp = [r for r in summary if r['study'] == 'strong' and r['dataset'] == 'full' and r['mode'] == 'omp']
        ax.plot([r['processes'] for r in omp], [r[metric] for r in omp], 's--', color='#704a8a', label='OpenMP full (current)')
        ax.set(xlabel='Processes / OpenMP threads', ylabel=label, xticks=PROCESSES, ylim=(0, None))
        ax.grid(alpha=.2); ax.legend(fontsize=8, ncol=2)
        fig.savefig(folder / f'strong-{metric}.png', dpi=170); plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(7.5, 3.1), layout='constrained')
    weak = [r for r in summary if r['study'] == 'weak']
    axes[0].plot(PROCESSES, [r['median_s'] * 1000 for r in weak], 'o-', color='#008477')
    axes[0].set(ylabel='Compute + reduction (ms)', xlabel='MPI processes', xticks=PROCESSES, ylim=(0,None))
    axes[1].plot(PROCESSES, [r['weak_efficiency'] for r in weak], 'o-', color='#4977a2')
    axes[1].axhline(1, color='gray', ls='--'); axes[1].set(ylabel='Weak efficiency T(1) / T(p)', xlabel='MPI processes', xticks=PROCESSES, ylim=(0,None))
    for ax in axes: ax.grid(alpha=.2)
    fig.savefig(folder / 'weak-scaling.png', dpi=170); plt.close(fig)
    fig, ax = plt.subplots(figsize=(7.5, 3.3), layout='constrained')
    ax.loglog([r['bytes'] for r in ping if r['bytes']], [r['median_rtt_s'] * 1e6 for r in ping if r['bytes']], 'o-', color='#008477')
    ax.axvline(768, ls='--', color='#b27833', label='Application histogram: 768 bytes')
    ax.set(xlabel='Message size (bytes)', ylabel='Median round-trip time (microseconds)'); ax.grid(alpha=.2); ax.legend()
    fig.savefig(folder / 'pingpong.png', dpi=170); plt.close(fig)
    fig, ax = plt.subplots(figsize=(7.5, 3.1), layout='constrained')
    for mode, marker in [('blocking','o'), ('overlap','s')]:
        rows = [r for r in summary if r['study']=='overlap' and r['mode']==mode]
        ax.plot([r['processes'] for r in rows], [r['median_s']*1000 for r in rows], marker+'-', label=mode)
    ax.set(xlabel='MPI processes', ylabel='Full application compute + communication (ms)', xticks=[2,4,8], ylim=(0,None))
    ax.grid(alpha=.2); ax.legend(); fig.savefig(folder/'overlap.png',dpi=170); plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mpiexec', default=shutil.which('mpiexec') or r'C:\Program Files\Microsoft MPI\Bin\mpiexec.exe')
    parser.add_argument('--mpi-arg', action='append', default=[], help='extra launcher argument; use --mpi-arg=--oversubscribe on Open MPI')
    parser.add_argument('--mpi', default='build/taxi-mpi.exe' if os.name=='nt' else 'build/taxi-mpi')
    parser.add_argument('--serial', default='build/taxi.exe' if os.name=='nt' else 'build/taxi')
    parser.add_argument('--data', type=Path, default=Path('data/processed'))
    parser.add_argument('--reference', type=Path, default=Path('results/reference.csv'))
    parser.add_argument('--out', type=Path, default=Path('results/phase2'))
    parser.add_argument('--plots', type=Path, default=Path('plots/phase2'))
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 3: parser.error('at least three repeats required')
    out = args.out; out.mkdir(parents=True, exist_ok=True)
    logs_dir = out/'logs'
    trials, summary, overlap, expected_tables = [], [], [], {}
    def mpi_run(p, file, mode, label, prefix=None):
        command = [args.mpiexec, *args.mpi_arg, '-n', p, args.mpi, file, mode, args.repeats]
        if prefix is not None: command.append(prefix)
        raw, wall = execute(command, logs_dir/f'{label}.txt')
        logs, table = parse(raw)
        return logs, table, wall
    def record(study, dataset, mode, p, logs, wall, baseline, expected, rows):
        verify(logs, rows, expected)
        times = []; load = float(next(r[1] for r in logs if r[0]=='load_s'))
        for r in logs:
            if r[0]!='trial': continue
            seconds = float(r[2]); times.append(seconds)
            item = dict(study=study,dataset=dataset,mode=mode,processes=p,trial=int(r[1]),seconds=seconds,checksum=int(r[-1]))
            if mode in ('collective','blocking','overlap'):
                item.update(compute_s=float(r[3]),exchange_s=float(r[4]),stage_s=float(r[5]),wait_s=float(r[6]),communication_control_s=float(r[7]),work_control_s=float(r[8]))
            else:
                item.update({k:'' for k in ['compute_s','exchange_s','stage_s','wait_s','communication_control_s','work_control_s']})
            trials.append(item)
        median = statistics.median(times)
        speedup = (baseline or median)/median
        row = dict(study=study,dataset=dataset,mode=mode,processes=p,rows=sum(int(r[1]) for r in rows),median_s=median,min_s=min(times),max_s=max(times),load_s=load,load_plus_median_s=load+median,launch_wall_s=wall,speedup=speedup,efficiency=speedup/p,weak_efficiency='')
        summary.append(row)
        save(out/'trials.csv',trials); save(out/'summary.csv',summary)
        print(study,dataset,mode,p,f'{median*1000:.3f} ms',flush=True)
        return median
    for dataset in ['100MB','500MB','full']:
        file=args.data/f'{dataset}.bin'
        raw,wall=execute([args.serial,file,'serial',1,'static',args.repeats],logs_dir/f'{dataset}-serial.txt')
        logs,expected=parse(raw); expected_tables[dataset]=expected
        if dataset=='full':
            reference=list(csv.reader(args.reference.read_text().splitlines()))[1:]
            if expected!=reference: raise ValueError('full serial differs from independent preprocessing reference')
        baseline=record('strong',dataset,'serial',1,logs,wall,None,expected,expected)
        for p in PROCESSES:
            logs,table,wall=mpi_run(p,file,'collective',f'{dataset}-mpi-{p}')
            record('strong',dataset,'collective',p,logs,wall,baseline,expected,table)
        if dataset=='full':
            for p in PROCESSES:
                raw,wall=execute([args.serial,file,'omp',p,'static',args.repeats],logs_dir/f'full-omp-{p}.txt')
                logs,table=parse(raw); record('strong',dataset,'omp',p,logs,wall,baseline,expected,table)
    source=args.data/'full.bin'; per_worker=source.stat().st_size//(48*8)
    if not per_worker: raise ValueError('weak scaling requires at least eight records')
    with tempfile.TemporaryDirectory(prefix='taxi-phase2-') as tmp:
        for p in PROCESSES:
            prefix=Path(tmp)/'prefix.bin'; prefix_file(source,prefix,per_worker*p)
            raw,_=execute([args.serial,prefix,'serial',1,'static',1],logs_dir/f'weak-reference-{p}.txt')
            _,expected=parse(raw)
            logs,table,wall=mpi_run(p,source,'collective',f'weak-{p}',per_worker*p)
            runtime=record('weak','prefix','collective',p,logs,wall,None,expected,table)
            if p==1: weak_baseline=runtime
            summary[-1].update(speedup='',efficiency='',weak_efficiency=weak_baseline/runtime)
    for p in [2,4,8]:
        for mode in ['blocking','overlap']:
            logs,table,wall=mpi_run(p,source,mode,f'overlap-{p}-{mode}')
            record('overlap','full',mode,p,logs,wall,baseline,expected_tables['full'],table)
        block=[r for r in trials if r['study']=='overlap' and r['processes']==p and r['mode']=='blocking']
        async_rows=[r for r in trials if r['study']=='overlap' and r['processes']==p and r['mode']=='overlap']
        med=lambda rows,key: statistics.median(r[key] for r in rows)
        c,w,o=med(async_rows,'communication_control_s'),med(async_rows,'work_control_s'),med(async_rows,'stage_s')
        overlap.append(dict(processes=p,blocking_median_s=med(block,'seconds'),overlap_median_s=med(async_rows,'seconds'),stage_blocking_s=med(block,'stage_s'),stage_overlap_s=o,communication_control_s=c,work_control_s=w,hidden_raw_s=c+w-o,hidden_fraction_clipped=max(0,min(1,(c+w-o)/c)) if c else 0,application_saved_s=med(block,'seconds')-med(async_rows,'seconds')))
    raw,_=execute([args.mpiexec,*args.mpi_arg,'-n',2,args.mpi,'pingpong',args.repeats],logs_dir/'pingpong.txt')
    ping_trials=list(csv.DictReader(io.StringIO(raw)))
    save(out/'pingpong-trials.csv',ping_trials)
    ping=[]
    for size in sorted({int(r['bytes']) for r in ping_trials}):
        values=[float(r['rtt_s']) for r in ping_trials if int(r['bytes'])==size]
        value=statistics.median(values)
        ping.append(dict(bytes=size,median_rtt_s=value,min_rtt_s=min(values),max_rtt_s=max(values),one_way_MB_s=2*size/value/1e6))
    save(out/'pingpong.csv',ping); save(out/'overlap.csv',overlap); save(out/'summary.csv',summary)
    metadata=dict(platform=platform.platform(),processor=platform.processor(),logical_cpus=os.cpu_count(),repeats=args.repeats,weak_rows_per_process=per_worker,command_args=vars(args),timing='Maximum rank elapsed; excludes input loading and process launch; one warmup; controls excluded',topology='See host rows in raw MPI logs',created_local=time.strftime('%Y-%m-%dT%H:%M:%S%z'),**machine_info())
    (out/'environment.json').write_text(json.dumps(metadata,default=str,indent=2))
    plots(summary,ping,overlap,args.plots)
    print('All hourly tables and trial checksums matched.',flush=True)


if __name__=='__main__': main()
