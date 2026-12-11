"""Create the Phase 2 DOCX from the supplied Phase 1 Word formatting."""
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from docx.text.paragraph import Paragraph
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
REF=ROOT/'reports/Phase 1 Report.docx'
OUT=ROOT/'reports/Phase 2 Report.docx'
QA=ROOT/'build/phase2-word'; QA.mkdir(parents=True,exist_ok=True)
reference_hash=hashlib.sha256(REF.read_bytes()).hexdigest()
with ZipFile(REF) as z:
    inventory={n:dict(bytes=len(z.read(n)),sha256=hashlib.sha256(z.read(n)).hexdigest()) for n in z.namelist()}
(QA/'reference-parts.json').write_text(json.dumps(inventory,indent=2))
(QA/'artifact.md').write_text(f'''# Phase 2 report template contract
Reference: {REF}
SHA-256: {reference_hash}
Reference render: reference.pdf and ref-1.png through ref-7.png, inspected with Word rendering.
Seven reference pages; one portrait Letter section, 8.5 x 11 inches; 1-inch margins; header/footer distances 0.5 inches; blank header/footer.
Body: 12-point Times New Roman, theme majorBidi resolved in Word; justified lowKashida alignment, 1.1583 line spacing, 8-point after-spacing. Clone document.xml/body/p[10] including paragraph and run properties.
Title block: p[1] centered 20-point Times New Roman phase label; p[2] centered 28-point Times New Roman title; p[3] centered authors and IDs; p[4] dataset link. Preserve author and link runs exactly.
Main headings: Heading1, 20-point Aptos Display, 0F4761 blue, 18-point before and 4-point after; clone p[5]. Secondary headings: Heading2, 16-point Aptos Display, same blue, 8-point before and 4-point after; clone p[17]. Source contains occasional directly overridden headings; use the recurring Aptos pattern.
Tables: clone first TableGrid table, black borders, white cells, bold 10-point header and 10-point dark 182E43 data, 3-point before/after cell paragraphs. Adapt widths and row count to Phase 2 data within 6.5-inch text width.
Figures: centered inline charts scaled proportionally, as in reference pages 5-6. Topology is a new figure using the same blue/white palette.
Slots: rewrite all Phase 1 topic body content with Phase 2 findings; preserve names, IDs, dataset link, GitHub hyperlink. Six intended pages: overview/method; MPI decomposition; strong scaling; weak scaling/I-O; ping-pong; overlap/conclusions. Reuse cloned paragraph/table patterns; explicit page breaks between these sections. Captions use the source 10-point table typography.
Package: preserve all original parts byte-for-byte except document.xml, its relationships, content types and core metadata; add new media. Existing unused media/relationships remain preserved. Inventory is reference-parts.json. No content controls, page fields or tracked changes are being edited. Keep original section properties and all style/theme/numbering definitions.
Gates: source hash unchanged, preserved parts unchanged, six final pages, all pages rendered in Word and visually inspected, no clipping or split tables. Final path differs from source.
''')

source=Document(REF); d=Document(REF)
patterns={k:deepcopy(source.paragraphs[i]._p) for k,i in [('phase',0),('title',1),('authors',2),('dataset',3),('h1',4),('body',9),('h2',16),('repo',58)]}
table_pattern=deepcopy(source.tables[0]._tbl)
body=d._element.body
for element in list(body):
    if element.tag!=qn('w:sectPr'): body.remove(element)

def clone_text(pattern,text):
    element=deepcopy(pattern)
    # Copy source paragraph properties and the source's first run properties.
    run=next((x for x in element if x.tag==qn('w:r')),None)
    rpr=deepcopy(run.find(qn('w:rPr'))) if run is not None and run.find(qn('w:rPr')) is not None else None
    for child in list(element):
        if child.tag!=qn('w:pPr'): element.remove(child)
    newrun=OxmlElement('w:r')
    if rpr is not None: newrun.append(rpr)
    t=OxmlElement('w:t'); t.text=text; t.set(qn('xml:space'),'preserve'); newrun.append(t); element.append(newrun)
    return element

def add(text=None,kind='body',newpage=False):
    element=deepcopy(patterns[kind]) if text is None else clone_text(patterns[kind],text)
    body.insert(len(body)-1,element)
    para=Paragraph(element,d._body)
    if newpage: para.paragraph_format.page_break_before=True
    return para

def h(text,newpage=False): return add(text,'h1',newpage)
def sub(text): return add(text,'h2')
def note(text):
    p=add(text)
    for r in p.runs: r.font.size=Pt(10)
    p.paragraph_format.keep_together=True
    return p
def table(headers,rows,widths):
    element=deepcopy(table_pattern)
    grid=element.find(qn('w:tblGrid'))
    for child in list(grid): grid.remove(child)
    for width in widths:
        col=OxmlElement('w:gridCol'); col.set(qn('w:w'),str(round(width*1440))); grid.append(col)
    templates=element.findall(qn('w:tr'))[:2]
    for row in element.findall(qn('w:tr')): element.remove(row)
    for i,values in enumerate([headers]+rows):
        row=deepcopy(templates[min(i,1)])
        cell_template=deepcopy(row.find(qn('w:tc')))
        for cell in row.findall(qn('w:tc')): row.remove(cell)
        trpr=row.find(qn('w:trPr'))
        if trpr is None: trpr=OxmlElement('w:trPr'); row.insert(0,trpr)
        trpr.append(OxmlElement('w:cantSplit'))
        if i==0: trpr.append(OxmlElement('w:tblHeader'))
        for value,width in zip(values,widths):
            cell=deepcopy(cell_template)
            cell.find(qn('w:tcPr')).find(qn('w:tcW')).set(qn('w:w'),str(round(width*1440)))
            p=cell.find(qn('w:p')); cell.replace(p,clone_text(p,str(value)))
            row.append(cell)
        element.append(row)
    body.insert(len(body)-1,element)

def chart(name,width=6.1):
    p=d.add_paragraph(); p.alignment=1
    p.paragraph_format.space_before=Pt(8); p.paragraph_format.space_after=Pt(4)
    p.add_run().add_picture(str(ROOT/'plots/phase2'/name),width=Inches(width))

def read(name):
    with (ROOT/'results/phase2'/name).open() as f: return list(csv.DictReader(f))
summary=read('summary.csv'); ping=read('pingpong.csv'); overlap=read('overlap.csv')
def pick(mode,p): return next(r for r in summary if r['study']=='strong' and r['dataset']=='full' and r['mode']==mode and int(r['processes'])==p)
def ms(r,key='median_s'): return f'{float(r[key])*1000:.2f}'

add('Phase 2 Report','phase')
add('NYC yellow taxi trip distances and MPI scaling','title')
add(kind='authors'); add(kind='dataset')
h('Phase 2 objective and findings')
add('Phase 2 extends the taxi query from OpenMP to MPI. For the full January 2015 dataset, serial computation takes 396.72 ms and eight MPI processes take 78.43 ms: 5.06× speedup. Eight OpenMP threads take 73.33 ms. These medians exclude loading and startup.')
add('All experiments use one Windows laptop. MPI ranks have separate memory and input ranges but share the physical CPU and memory system. These results demonstrate local process scaling, not performance across physical nodes.')
h('Dataset and coverage')
table(['Input','Records','Bytes'],[['Raw January CSV','12,748,986','1,985,964,692'],['Cleaned binary','12,435,056','596,882,688'],['100 MB prefix','2,083,333','99,999,984'],['500 MB prefix','10,416,666','499,999,968']],[2.5,1.8,2.2])
add('The computation is unchanged from Phase 1: each trip contributes count, metered metres, direct great-circle metres and elapsed seconds to one of 24 pickup-hour buckets. The cleaned binary uses 48 bytes per trip. Distances are rounded before accumulation into 64-bit integer totals.')
sub('Environment and timing')
add('Tests use Windows 11, an Intel Core i5-11400H (6 cores, 12 logical processors), GCC 16.2.0 with -O3 and C++17, and Microsoft MPI 10.1.12498.52. Each configuration has one warmup and five measured passes. MPI timing takes the maximum rank elapsed, including final communication. Affinity was not pinned.')

h('MPI decomposition and correctness',True)
sub('How processes share the work')
add('Rank r reads floor(N/p) + [r < N mod p] consecutive records, starting at r × floor(N/p) + min(r, N mod p). Each rank seeks directly to its byte range. This balances record counts to within one, preserves sequential access, and avoids sending the whole file through rank zero. A multi-node run requires the same input path on every host.')
# A compact engineering diagram, styled to match the reference's blue headings.
im=Image.new('RGB',(1500,420),'white'); draw=ImageDraw.Draw(im)
font=ImageFont.truetype('C:/Windows/Fonts/times.ttf',32); blue='#0F4761'
def box(rect,text):
    draw.rectangle(rect,outline=blue,width=3)
    x0,y0,x1,y1=rect; draw.text(((x0+x1)/2,(y0+y1)/2),text,font=font,fill=blue,anchor='mm')
box((400,10,1100,80),'Shared binary file: separate rank ranges')
for i,label in enumerate(['Rank 0','Rank 1','…','Rank p − 1']):
    x=15+380*i; draw.line((750,80,x+160,160),fill=blue,width=3); box((x,160,x+320,235),label); draw.line((x+160,235,750,320),fill=blue,width=3)
box((350,320,1150,400),'MPI_Reduce → 24 hourly result rows')
im.save(QA/'topology.png')
p=d.add_paragraph(); p.alignment=1; p.add_run().add_picture(str(QA/'topology.png'),width=Inches(6.3))
note('Figure 1. Measured topology: one host with multiple independent MPI processes. Only partial result tables are exchanged.')
table(['MPI operation','Purpose'],[
['MPI_Bcast / MPI_Gather','Share the selected row count; record rank hostnames.'],
['MPI_Reduce with MPI_SUM','Combine 96 signed 64-bit counters.'],
['MPI_Send / MPI_Recv','Transfer first-half tables; run ping-pong exchanges.'],
['MPI_Isend / MPI_Irecv','Transfer first-half tables while computing the second half.'],
['MPI_Waitall / MPI_Barrier','Complete requests before buffer reuse; align trial starts.']],[2.65,3.85])
sub('Correctness checks')
add('Every final MPI and OpenMP hourly table matched the serial result for the same input. The full serial table also matched the independent NumPy preprocessing reference. Every warmup and trial checksum matched. All 39 integration cases passed, including uneven partitions, ranks with zero records, and empty, truncated or invalid-hour inputs.')
note('Each table is 24 hours × 4 counters × 8 bytes = 768 bytes. Integer sums make the answer independent of reduction order. Fatal input errors abort the communicator; the file format retains the Phase 1 little-endian layout.')

h('Strong scaling and OpenMP comparison',True)
add('Strong scaling fixes the input and increases workers. Speedup S = Tₛ / Tₚ uses each input’s current serial median; efficiency E = S/p. The table compares full-month results; the plots cover all three sizes.')
table(['Workers','MPI (ms)','OpenMP (ms)','MPI S','MPI E'],[[str(p),ms(pick('collective',p)),ms(pick('omp',p)),f'{float(pick("collective",p)["speedup"]):.2f}',f'{100*float(pick("collective",p)["efficiency"]):.1f}%'] for p in [1,2,4,8]],[.8,1.45,1.5,1.3,1.45])
chart('strong-speedup.png',5.1)
chart('strong-efficiency.png',5.1)
note('Figures 2–3. Median speedup and efficiency after one warmup and five measured passes. The current full serial baseline is 396.72 ms.')
add('Eight workers share six physical cores; frequency, memory traffic and synchronization limit scaling. Efficiencies over 100% reflect timing/cache variation. Phase 1 quotes 77.2 ms for eight-thread OpenMP, but its saved CSV gives 102.83 ms; the current 73.33 ms rerun is the direct comparison.')

h('Weak scaling and loading costs',True)
add('Weak scaling keeps 1,554,382 trips, or 74.61 MB, per process. Total input grows from one eighth of the month to the full month. Each prefix is checked against its own serial result. Weak efficiency is T(1)/T(p).')
chart('weak-scaling.png',6.1)
weak=[r for r in summary if r['study']=='weak']
table(['Processes','Total trips','Median (ms)','Weak efficiency'],[[r['processes'],f'{int(r["rows"]):,}',ms(r),f'{float(r["weak_efficiency"])*100:.1f}%'] for r in weak],[1.0,2.0,1.65,1.85])
add('Efficiency stays close to 100% through four processes and falls to 67.8% at eight. Adding ranks on one laptop does not add physical memory bandwidth or CPU cores. A multi-node experiment could behave differently because it adds resources as well as communication cost.')
sub('Loading is outside the kernel timer')
table(['Full dataset','Load/validate (ms)','Kernel (ms)','Indicative sum (ms)'],[[label,ms(pick(mode,p),'load_s'),ms(pick(mode,p)),ms(pick(mode,p),'load_plus_median_s')] for label,mode,p in [('Serial','serial',1),('MPI, 8 ranks','collective',8),('OpenMP, 8 threads','omp',8)]],[1.55,1.75,1.35,1.85])
add('Load time is a single observation per launch and includes allocation, file access and validation. File caching and run order influence it. MPI validates disjoint partitions concurrently; the Phase 1 executable validates on one thread. The sum is descriptive, not a repeated end-to-end benchmark. Whole-launch wall time also includes warmups and all repeats.')
note('At eight ranks on full input, median maximum compute time is 78.40 ms and maximum reduction-call time is 6.83 ms. The latter includes waiting for slower ranks. These component maxima can come from different ranks, overlap in time, and must not be added.')

h('Latency versus bandwidth',True)
add('Two ranks exchange a message and its echo. Rank zero times the full round trip, avoiding clock synchronization between ranks. Message sizes range from zero bytes to 4 MiB. Each size has a warmup and five measured batches of 20–2,000 round trips; the reported RTT is the median batch-average RTT.')
chart('pingpong.png',6.1)
chosen=[next(r for r in ping if int(r['bytes'])==n) for n in [0,48,768,4096,65536,1048576,4194304]]
table(['Payload (bytes)','Median RTT (µs)','Effective one-way MB/s'],[[r['bytes'],f'{float(r["median_rtt_s"])*1e6:.3f}',f'{float(r["one_way_MB_s"]):.1f}' if int(r['bytes']) else '—'] for r in chosen],[1.7,2.1,2.7])
sub('Relating the curve to the application')
add('Messages of 1–64 bytes take roughly 0.6 µs per round trip and are latency dominated. The 768-byte result table takes 0.845 µs. From tens of KiB upward, transfer size increasingly matters; 1 MiB takes 168.47 µs. Protocol and cache effects prevent a single sharp transition or constant bandwidth across the entire range.')
add('With eight ranks, rank zero receives seven first-half tables, totalling 5,376 payload bytes. The final reduction combines another 768-byte table per rank; its internal traffic depends on MPI’s algorithm. Direct range reads keep the 596.88 MB input out of these messages. Effective throughput is 2 × bytes / RTT in decimal MB/s. These are same-host measurements, not Ethernet bandwidth.')

h('Communication overlap and conclusions',True)
chart('overlap.png',5.2)
table(['Ranks','Blocking (ms)','Nonblocking (ms)','C (µs)','C + W − O (µs)'],[[r['processes'],ms(r,'blocking_median_s'),ms(r,'overlap_median_s'),f'{float(r["communication_control_s"])*1e6:.1f}',f'{float(r["hidden_raw_s"])*1e6:.1f}'] for r in overlap],[.6,1.35,1.55,1.0,2.0])
sub('What was overlapped')
add('Each rank computes its first half, posts MPI_Isend or MPI_Irecv, computes the second half, then calls MPI_Waitall. Send buffers remain unchanged and receive buffers are read only after completion. Both variants finish with the same second-half reduction.')
add('C is isolated blocking communication, W is independent second-half computation, and O is the combined post/compute/wait stage. C + W − O estimates hidden time. Estimates above C at two/four ranks and below zero at eight ranks show that work variation overwhelms the tiny communication cost. Clipping the fraction to [0,1] does not make it reliable.')
add('No consistent overlap benefit was demonstrated: four ranks show a small saving, two and eight are slower, and trial ranges overlap. Tiny messages leave little time to hide; request overhead and synchronization remain. Nonblocking MPI does not guarantee background progress. The collective mode remains the simplest implementation.')
sub('Limitations and reproducibility')
note('Repeat on physical nodes with controlled affinity, power settings and cold/warm I/O. Hybrid/GPU and RPC were optional and are not included. OpenMP + MPI + future Hadoop totals three models; the overall four-model requirement still needs C++ threads/atomics or CUDA.')
note('Run scripts/run_phase2.ps1 from the repository root. Setup and hostfile examples: reports/PHASE2.md. Raw trials, topology and metadata: results/phase2/. Charts: plots/phase2/. Report data: summary.csv, trials.csv, pingpong.csv and overlap.csv in results/phase2/. Assignment: supplied SW 401 project description, Phase 2, pp. 3–4.')
add(kind='repo')

d.core_properties.title='NYC yellow taxi trip distances and MPI scaling'
d.core_properties.author='Ahmed Wael and Seif Amr'
stage=QA/'working.docx'; d.save(stage)
# Preserve source styles, theme, numbering and opaque package parts byte-for-byte.
editable={'word/document.xml','word/_rels/document.xml.rels','[Content_Types].xml','docProps/core.xml'}
with ZipFile(REF) as original, ZipFile(stage) as generated, ZipFile(OUT,'w',ZIP_DEFLATED) as target:
    original_names=set(original.namelist())
    for name in original.namelist():
        target.writestr(name,generated.read(name) if name in editable else original.read(name))
    for name in generated.namelist():
        if name not in original_names: target.writestr(name,generated.read(name))
with ZipFile(REF) as original, ZipFile(OUT) as final:
    for name in original.namelist():
        if name not in editable: assert original.read(name)==final.read(name),name
assert hashlib.sha256(REF.read_bytes()).hexdigest()==reference_hash
print(OUT)
print('Source unchanged; all preserve-only package parts identical.')
