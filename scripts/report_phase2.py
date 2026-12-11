"""Build the six-page Phase 2 report from recorded CSV measurements."""
import csv
import json
import statistics
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Image, Table, TableStyle
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon

ROOT=Path(__file__).resolve().parents[1]
RESULTS=ROOT/'results/phase2'; PLOTS=ROOT/'plots/phase2'
OUT=ROOT/'output/pdf/phase-2-report.pdf'

def read(name):
    with (RESULTS/name).open() as f: return list(csv.DictReader(f))

def main():
    rows=read('summary.csv'); ping=read('pingpong.csv'); overlap=read('overlap.csv'); trials=read('trials.csv')
    env=json.loads((RESULTS/'environment.json').read_text())
    cleaning=json.loads((ROOT/'results/cleaning.json').read_text())
    def select(mode, p, dataset='full', study='strong'):
        return next(r for r in rows if r['study']==study and r['dataset']==dataset and r['mode']==mode and int(r['processes'])==p)
    def f(row,key='median_s'): return float(row[key])
    def ms(row,key='median_s'): return f'{1000*f(row,key):.2f}'
    serial=select('serial',1); mpi=select('collective',8); omp=select('omp',8)
    with (ROOT/'results/summary.csv').open() as stream: old=list(csv.DictReader(stream))
    old_omp=next(r for r in old if r['dataset']=='full' and r['mode']=='omp' and r['threads']=='8' and r['schedule']=='static')
    styles=getSampleStyleSheet()
    ink=colors.HexColor('#183743'); teal=colors.HexColor('#087f73'); muted=colors.HexColor('#536a75')
    styles.add(ParagraphStyle(name='Body2',fontName='Helvetica',fontSize=10,leading=13.5,textColor=ink,spaceAfter=8))
    styles.add(ParagraphStyle(name='Small2',parent=styles['Body2'],fontSize=8.4,leading=11,spaceAfter=6,textColor=muted))
    styles.add(ParagraphStyle(name='Title2',fontName='Helvetica-Bold',fontSize=27,leading=31,textColor=ink,spaceAfter=14))
    styles.add(ParagraphStyle(name='Head2',fontName='Helvetica-Bold',fontSize=14,leading=18,textColor=teal,spaceBefore=9,spaceAfter=8))
    styles.add(ParagraphStyle(name='Cell2',fontName='Helvetica',fontSize=8.5,leading=11,textColor=ink))
    story=[]
    def p(text,style='Body2'): story.append(Paragraph(text,styles[style]))
    def h(text): p(text,'Head2')
    def title(n,text):
        if n>1: story.append(PageBreak())
        p(f'PHASE 2 / {n:02d}', 'Small2'); p(text,'Title2')
    def img(name,height=190): story.append(Image(str(PLOTS/name),width=480,height=height)); story.append(Spacer(1,7))
    def table(headers, data, widths=None):
        values=[[Paragraph(escape(str(v)),styles['Cell2']) for v in row] for row in [headers]+data]
        t=Table(values,colWidths=widths or [480/len(headers)]*len(headers),hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e4f1ed')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f3f6f7')]),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
        story.append(t); story.append(Spacer(1,10))
    title(1,'Taxi analytics across MPI processes')
    p('SW 401 - Parallel and Distributed Systems<br/>Ahmed Wael and Seif Amr<br/>Phase 2: Scaling Across Nodes', 'Small2')
    h('Question and measured outcome')
    p(f'How much farther do yellow taxis travel than the direct distance between pickup and drop-off? The January 2015 query aggregates trip count, metered metres, great-circle metres and elapsed seconds by pickup hour. On the full cleaned month, eight MPI processes take <b>{ms(mpi)} ms</b> versus <b>{ms(serial)} ms</b> sequentially: <b>{f(mpi,"speedup"):.2f}x speedup</b>.')
    p('The implementation uses distributed-memory message passing, but all recorded runs use one Windows laptop. These measurements establish local process scaling; they do not establish network or multi-machine scalability.')
    h('Data and decomposition')
    p(f'The original CSV contains {cleaning["raw"]:,} trips ({cleaning["raw_bytes"]/1e9:.3f} GB). Phase 1 retains {cleaning["kept"]:,} trips in {cleaning["processed_bytes"]/1e6:.2f} MB. Each 48-byte record stores endpoint coordinates, metered miles, pickup hour and duration. MPI reuses the cleaned file and the unchanged distance calculation.')
    diagram=Drawing(480,172)
    def box(x,y,w,ht,label):
        diagram.add(Rect(x,y,w,ht,rx=5,ry=5,fillColor=colors.HexColor('#e4f1ed'),strokeColor=teal))
        diagram.add(String(x+w/2,y+ht/2-3,label,fontName='Helvetica',fontSize=9,textAnchor='middle',fillColor=ink))
    box(115,132,250,30,'Shared local file: 48-byte trip records')
    for i,label in enumerate(['Rank 0','Rank 1','...','Rank p-1']):
        x=5+i*123; box(x,69,100,32,label+' / local sum')
        diagram.add(Line(240,132,x+50,101,strokeColor=muted))
        diagram.add(Line(x+50,69,240,37,strokeColor=muted))
    box(115,7,250,30,'MPI_Reduce -> 24 hourly rows at rank 0')
    story.append(diagram)
    p('Figure 1. Each rank seeks to its own contiguous file range. Only compact integer histograms are combined. Measured topology: one host, multiple independent processes.', 'Small2')
    p('Rank r gets floor(N/p) + [r &lt; N mod p] rows, starting at r*floor(N/p) + min(r, N mod p). This balances record count to within one and preserves sequential access. The per-trip calculation is approximately uniform. A cluster must expose the same file at every rank.', 'Body2')

    title(2,'Implementation and measurement')
    h('MPI operations serve different purposes')
    table(['Operation','Use'],[
        ['MPI_Bcast / MPI_Gather','Share selected row count; record each rank\'s actual host name.'],
        ['MPI_Reduce (MPI_SUM)','Combine 96 int64 counters, a 768-byte hourly table.'],
        ['MPI_Send / MPI_Recv','Blocking first-half histogram transfer; ping-pong exchanges.'],
        ['MPI_Isend / MPI_Irecv','Transfer first-half histogram while computing the second half.'],
        ['MPI_Waitall / MPI_Barrier','Complete requests before buffer access; align trial starts.']
    ],[180,300])
    p('The collective mode scans one local partition and reduces its histogram. For the overlap study, every rank scans its first half, sends that partial histogram to rank zero, then scans its second half. Blocking and nonblocking variants use the same work and final second-half reduction. Distinct receive buffers and immutable send buffers remain alive until requests complete.')
    h('Timing protocol')
    p(f'Each configuration has one discarded warmup and {env["repeats"]} measured passes. Tables report medians; CSV files retain every pass and its checksum. MPI application time is the <b>maximum rank elapsed</b>, including computation and final communication. Input loading/validation, process launch, diagnostic reductions and isolated overlap controls are outside that timer. Rank clocks are used only for local durations.')
    p('Load time is recorded separately. An indicative load + median sum is available, but is not a repeated end-to-end benchmark. Whole-launch wall time includes all repetitions and controls. Component maxima may come from different ranks and cannot be added to reconstruct the total.')
    h('Environment and verification')
    p('Windows laptop; Intel Core i5-11400H, 6 physical cores / 12 logical processors; MSYS2 UCRT64 GCC 16.2.0, -O3 -std=c++17; Microsoft MPI runtime 10.1.12498.52. OpenMP uses the same optimized kernel and static scheduling. Affinity was not pinned. CPU frequency, background work and operating-system caching can vary.')
    p('Every MPI and OpenMP final hourly table matched the corresponding serial result exactly. The full serial table also matched the independent NumPy preprocessing reference. Every warmup and trial checksum matched. A separate 39-case integration suite covers 1, 7 and 49 records across all three MPI modes and 1/2/4/8 ranks, plus empty, truncated and invalid-hour files. These include ranks with no records.')
    p('Integer metre/second sums avoid reduction-order rounding differences. Input errors abort the communicator. The binary format assumes the existing little-endian 48-byte layout; arbitrary cross-endian input portability is outside this implementation.', 'Small2')
    full8=[r for r in trials if r['study']=='strong' and r['dataset']=='full' and r['mode']=='collective' and r['processes']=='8']
    compute_ms=statistics.median(float(r['compute_s']) for r in full8)*1000
    reduce_ms=statistics.median(float(r['exchange_s']) for r in full8)*1000
    p(f'For full input at eight ranks, median maximum local compute is {compute_ms:.2f} ms and median maximum reduction-call duration is {reduce_ms:.2f} ms. Reduction duration includes waiting for slower ranks, not just transporting 768 bytes. These separate rank maxima overlap in time and are not additive.', 'Small2')

    title(3,'Strong scaling and OpenMP')
    p('Strong scaling keeps the input fixed. S = current serial median / parallel median; E = S/p. The three sizes contain 2,083,333; 10,416,666; and 12,435,056 trips, respectively.')
    table(['Workers','MPI full (ms)','OpenMP full (ms)','MPI S','MPI E'],[
        [p_,ms(select('collective',p_)),ms(select('omp',p_)),f'{f(select("collective",p_),"speedup"):.2f}',f'{100*f(select("collective",p_),"efficiency"):.1f}%'] for p_ in [1,2,4,8]
    ])
    img('strong-speedup.png',202)
    img('strong-efficiency.png',202)
    p(f'Figures 2-3. Current full serial: {ms(serial)} ms. Eight-worker MPI: {ms(mpi)} ms; OpenMP: {ms(omp)} ms. The saved Phase 1 CSV gives {float(old_omp["median_s"])*1000:.2f} ms for eight-thread OpenMP, while its README quotes 77.2 ms. Those historical records disagree; the current rerun is the direct comparison.', 'Small2')
    p('Scaling flattens toward eight workers on six physical cores. Shared CPU resources, frequency changes, memory traffic and MPI synchronization all contribute; these experiments do not isolate their individual costs. Slight speedups above p in a subset are plausible timing/cache variation, not evidence of an algorithmic superlinear gain.', 'Small2')

    title(4,'Weak scaling and loading costs')
    weak=[r for r in rows if r['study']=='weak']
    p(f'Each process handles {env["weak_rows_per_process"]:,} trips ({env["weak_rows_per_process"]*48/1e6:.2f} MB), so total input grows with p. The benchmark reads prefixes of the original month, checks each against a serial prefix result, and reports weak efficiency T(1)/T(p).')
    img('weak-scaling.png',206)
    table(['Processes','Total trips','Compute + reduce (ms)','Weak efficiency'],[[r['processes'],f'{int(r["rows"]):,}',ms(r),f'{100*f(r,"weak_efficiency"):.1f}%'] for r in weak],[72,130,155,123])
    p(f'Weak efficiency stays near 100% through four processes and reaches {100*f(weak[-1],"weak_efficiency"):.1f}% at eight. More processes share a fixed number of physical cores and a fixed memory system. A true multi-node test would add resources as the dataset grows; this laptop experiment cannot predict that result.')
    h('Loading changes the practical picture')
    table(['Full dataset','Load + validation (ms)','Timed kernel (ms)','Indicative sum (ms)'],[
        ['Serial',ms(serial,'load_s'),ms(serial),ms(serial,'load_plus_median_s')],
        ['MPI / 8',ms(mpi,'load_s'),ms(mpi),ms(mpi,'load_plus_median_s')],
        ['OpenMP / 8',ms(omp,'load_s'),ms(omp),ms(omp,'load_plus_median_s')]
    ],[100,150,110,120])
    p('Loading is a one-off observation per launch. It includes allocation, file access and validation, and depends on the file cache and execution order. MPI validates disjoint partitions concurrently; the existing Phase 1 executable validates on one thread. These load figures are therefore descriptive, not a controlled storage-speed comparison. Startup and file I/O must be included in a separate cold/warm end-to-end study before making deployment claims.')

    title(5,'Latency versus bandwidth')
    p('Exactly two ranks exchange a message and its echo. Rank zero measures the round trip, avoiding cross-rank clock synchronization. Each size gets a warmup and five measured batches; batches use 20 to 2,000 round trips depending on size. Reported RTT is the median batch-average RTT. Sizes span zero bytes to 4 MiB.')
    img('pingpong.png',190)
    chosen=[next(r for r in ping if int(r['bytes'])==n) for n in [0,48,768,4096,65536,1048576,4194304]]
    table(['Payload','Median RTT (us)','Effective one-way MB/s'],[[r['bytes'],f'{f(r,"median_rtt_s")*1e6:.3f}',f'{f(r,"one_way_MB_s"):.1f}' if int(r['bytes']) else '-'] for r in chosen],[130,160,190])
    small=next(r for r in ping if r['bytes']=='768'); large=next(r for r in ping if r['bytes']=='1048576')
    h('Relating the curve to taxi aggregation')
    p(f'Tiny messages are approximately latency dominated: 1-64 bytes take about 0.6 microseconds per round trip here. At 768 bytes, the application table takes {f(small,"median_rtt_s")*1e6:.3f} microseconds. From tens of KiB upward, transfer size increasingly matters; 1 MiB takes {f(large,"median_rtt_s")*1e6:.2f} microseconds. The curve also shows protocol/cache effects, so there is no single sharp transition or constant bandwidth across the whole range.')
    p('Each worker sends a 768-byte first-half table in the overlap variant; rank zero receives 7 such messages (5,376 payload bytes) with eight ranks. The final reduction combines another 768-byte table per rank. Its internal traffic depends on MPI\'s algorithm. Direct partition reads keep the 596.88 MB trip file out of point-to-point messages.')
    p('These are same-host MPI transport measurements. Effective bandwidth = 2*payload/RTT, using decimal MB/s; it is not an Ethernet bandwidth measurement. Cluster ping-pong results and contention could differ substantially.', 'Small2')

    title(6,'Overlap and conclusions')
    img('overlap.png',160)
    table(['Ranks','Blocking (ms)','Nonblocking (ms)','C (us)','C + W - O (us)'],[[r['processes'],ms(r,'blocking_median_s'),ms(r,'overlap_median_s'),f'{f(r,"communication_control_s")*1e6:.1f}',f'{f(r,"hidden_raw_s")*1e6:.1f}'] for r in overlap],[55,105,110,75,135])
    p('C is isolated blocking transfer time, W is independent second-half compute time, and O is the combined nonblocking post/compute/wait stage. The raw hidden-time estimate is C + W - O. Estimates above C at two/four ranks and a negative estimate at eight ranks show that millisecond-scale work variation overwhelms microsecond-scale communication. Clipping the fraction to [0,1] does not make it reliable.')
    p('<b>No consistent useful overlap was demonstrated.</b> Four ranks show a small application saving; two and eight ranks are slower. Trial ranges overlap. With just 768 bytes per message, the maximum plausible communication saving is tiny, while request management and synchronization add cost. Nonblocking calls also do not guarantee progress during CPU work. The collective mode remains the simplest main implementation.')
    h('Reproduce and inspect the evidence')
    p('From the repository root: <font name="Courier">.\\scripts\\run_phase2.ps1</font><br/>Then: <font name="Courier">python scripts/video_phase2.py</font><br/>Setup and Linux/hostfile examples: reports/PHASE2.md. Report source: scripts/report_phase2.py. CSV trials, topology logs and environment metadata: results/phase2/. Charts: plots/phase2/.', 'Small2')
    h('Limitations and next steps')
    p('Repeat on two physical hosts with controlled affinity, power settings and cold/warm I/O. Use more independent launches to estimate uncertainty. Re-evaluate overlap if a future stage exchanges larger data. Hybrid MPI/OpenMP and RPC were optional and are not included. Across all phases, OpenMP + MPI + Hadoop is only three models; the four-model course requirement still needs C++ threads/atomics or CUDA.', 'Small2')
    h('Sources and scope')
    p('Assignment: SW 401 - Course Project Description, Phase 2, pp. 3-4 (supplied PDF; labelled Fall 2025). Dataset source and cleaning: data/README.md and results/cleaning.json. Historical comparison: results/summary.csv. Current numbers: results/phase2/*.csv. Microsoft MPI runtime: <link href="https://www.microsoft.com/en-us/download/details.aspx?id=105289" color="#087f73">official download and requirements</link>. The existing repository labels the course Fall 2026; no calendar deadline is inferred here.', 'Small2')
    OUT.parent.mkdir(parents=True,exist_ok=True)
    def footer(canvas,doc):
        canvas.setStrokeColor(colors.HexColor('#cbdad9')); canvas.line(55,43,540,43)
        canvas.setFont('Helvetica',8); canvas.setFillColor(muted)
        canvas.drawString(55,30,'SW 401  /  TAXI ANALYTICS  /  SINGLE-HOST MPI MEASUREMENTS')
        canvas.drawRightString(540,30,str(doc.page))
    doc=SimpleDocTemplate(str(OUT),pagesize=A4,rightMargin=55,leftMargin=55,topMargin=43,bottomMargin=57,title='Taxi Analytics - Phase 2',author='Ahmed Wael and Seif Amr')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    print(OUT)

if __name__=='__main__': main()
