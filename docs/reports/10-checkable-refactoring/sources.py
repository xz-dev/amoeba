"""Check a pinned source bundle. No network or C execution unless requested."""
import argparse
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from method import distinguish

if not __debug__:
    raise SystemExit('Run without -O')
cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument('cache', type=Path)
cli.add_argument('--fetch', action='store_true', help='download missing public sources')
cli.add_argument('--cc', action='store_true', help='compile hash-checked AVAIL and queue slices with mock inputs')
cli.add_argument('--rust', action='store_true', help='also compare the two Rust rewrites to the C slices')
args = cli.parse_args()
if args.rust and not args.cc:
    cli.error('--rust requires --cc')

repos = {'L': 'torvalds/linux', 'F': 'freebsd/freebsd-src', 'O': 'openbsd/src'}
versions = {'L': '7d0a66e4bb9081d75c82ec4957c50034cb0ea449',
            'F': '7aedc8de6446ad5a10d553b926423c689f0a3363',
            'O': '8eb219b328bbae94f399e94ac9dfc51ec56dbb53',
            'P': '57035fd517131b3b5c05fb35e0516d6c89353b40',
            'B': '128584fd88017e35bdf350a45ddbf3db69453bff'}
files = '''
L L-virtio_net.c drivers/net/virtio_net.c
L L-dev.c net/core/dev.c
L L-gro.c net/core/gro.c
L gro.h include/net/gro.h
L L-netdevice.h include/linux/netdevice.h
L L-skbuff.h include/linux/skbuff.h
L af_inet.c net/ipv4/af_inet.c
L L-ip_input.c net/ipv4/ip_input.c
L linux.c drivers/virtio/virtio_balloon.c
L linux.h include/uapi/linux/virtio_balloon.h
L mm.c mm/show_mem.c
L L-memory.c mm/memory.c
F F-if_vtnet.c sys/dev/virtio/network/if_vtnet.c
F F-if_vtnetvar.h sys/dev/virtio/network/if_vtnetvar.h
F F-if.c sys/net/if.c
F F-if_ethersubr.c sys/net/if_ethersubr.c
F F-netisr.c sys/net/netisr.c
F F-ip_input.c sys/netinet/ip_input.c
O O-if_vio.c sys/dev/pv/if_vio.c
O O-virtio.c sys/dev/pv/virtio.c
O O-if.c sys/net/if.c
O O-if.h sys/net/if.h
O O-ifq.c sys/net/ifq.c
O O-ifq.h sys/net/ifq.h
O O-mbuf.h sys/sys/mbuf.h
O O-intrmap.c sys/kern/kern_intrmap.c
O O-if_ethersubr.c sys/net/if_ethersubr.c
O O-ip_input.c sys/netinet/ip_input.c
P bsd.c sys/dev/virtio/balloon/virtio_balloon.c
P bsd.h sys/dev/virtio/balloon/virtio_balloon.h
P bsd-meter.h sys/sys/vmmeter.h
P F-vm_fault.c sys/vm/vm_fault.c
P F-vm_pageout.c sys/vm/vm_pageout.c
P F-param.h sys/amd64/include/param.h
P F-sparam.h sys/sys/param.h
B pre.c sys/dev/virtio/balloon/virtio_balloon.c
'''
spec = 'https://docs.oasis-open.org/virtio/virtio/'
urls = {'desc.tex': spec + 'v1.4/cs01/tex/device-types/balloon/description.tex',
        'net.tex': spec + 'v1.4/cs01/tex/device-types/net/description.tex',
        '12.tex': spec + 'v1.2/cs01/tex/content.tex'}
for row in files.strip().splitlines():
    project, key, path = row.split()
    urls[key] = f'https://raw.githubusercontent.com/{repos.get(project, repos["F"])}/{versions[project]}/{path}'

# One signed diff anchor per selected change. A token hit is not a semantic proof.
changes = '''
L 296f96fcfc160e29c01819c0c7b20c2dc8320edd +netif_rx_schedule(vi->dev
L 8329d98e480250ef5f5a083f9c3af50510b5e65d +if (received < budget)
L 6c0cd7c000dc0851035c5003bf9d47733d0b257b +napi_weight = 128
L 4265f161b6bb7b31163671329b1142b9023bf4e3 +napi_schedule_prep(napi)
L 986a4f4d452dec004697f667439d27c3fda9c928 +vi->curr_queue_pairs = 1
L d73bcd2c28e3c77d9f52d42a45a52455488e287e +.set_channels = virtnet_set_channels
L 4490001029012539937ff02778fe6180613fa949 +virtnet_set_affinity(vi)
L a220871be66f99d8957c693cf22ec67ecbd9c23a +virtnet_set_queues(vi, vi->curr_queue_pairs)
F 10b59a9b4add0320d52c15ce057dd697261e7dfc +taskqueue_enqueue_fast(sc->vtnet_tq, &sc->vtnet_rx_intr_task)
F 6632efe40da2e4f78d75a2e4e7434fef14139e3e -vtnet_rx_intr_task(void *arg, int pending)
F 8f3600b1087d7e23c2895a21d6ee02043bcc67d2 +i = m->m_pkthdr.flowid % npairs
F b470419ea52ae5c93ac9892b2ed48aba0e7b4047 +features &= ~VIRTIO_NET_F_MQ
F bd8809df20beff55d28d556d891170290d44b28f +i < sc->vtnet_req_vq_pairs
O 25099c2d4bbeb4fcbff5b2b5c707aa0b59cbfcd0 +ether_input_mbuf(ifp, m)
O 447a2df6d38b05459fd3dc304660a3ede031834a +if_rxr_livelocked(&sc->sc_rx_ring)
O 319dd760053b941d54bf16e0b9f204ec71fbbbc3 +sc->sc_nqueues = 1
O 399b2cc5683e5974f9adacfd68ba7164da0238a5 +if_attach_iqueues(ifp, sc->sc_nqueues)
O 5e0634cbc7d1742c13062d60aaf4068a995137f4 -if_attach_iqueues(ifp, sc->sc_nqueues)
O ff0ccef3c10d0f4cfabce3e33cd26fe007d64b40 +if_attach_iqueues(ifp, sc->sc_nqueues)
O dd246627858a314208586651c5cbf1c888688bba +sc->sc_nqueues = intrmap_count
O c6d6c1ee0dc192fdad3a329c8cc3bf690da9c752 +m->m_pkthdr.ph_flowid =
O 636dc05f3c5f143cc6ed25716f673b58d64eca69 +MIN(va->va_nintr - 2, IF_MAX_VECTORS)
P c21ff79594d946103c54c7a3d631c2af35441127 +virtqueue_notify(sc->vtballoon_stats_vq)
P 28b72b71924a6736424a403c15b5f7a6a8ff2adf +EVENTHANDLER_REGISTER(vm_lowmem,
P 830152059de4981b083fd820fdb3308f63e89ffd +sc->vtballoon_timeout = VTBALLOON_LOWMEM_TIMEOUT
P 128584fd88017e35bdf350a45ddbf3db69453bff +if (inactive > 0)
P 57035fd517131b3b5c05fb35e0516d6c89353b40 +available += count - target
'''


def load(key, url):
    path = args.cache / key
    if args.fetch and not path.exists():
        with urlopen(url, timeout=25) as response:
            data = response.read()
        with path.open('xb') as out:
            out.write(data)
    return path.read_bytes()


def check(bundle, expected):
    hashes = ''.join(sha256(bundle[k]).hexdigest() for k in sorted(bundle))
    actual = sha256(hashes.encode()).hexdigest()
    if actual != expected:
        raise SystemExit(f'Snapshot mismatch: {actual}. Recheck sources before interpreting results.')


if args.fetch:
    args.cache.mkdir(parents=True, exist_ok=True)
raw = {k: load(k, url) for k, url in urls.items()}
check(raw, 'f90870c654d948a663026b9cd7d5cc8a703a1e1ea77a129105f1aa6955cbca08')
src = {k: v.decode() for k, v in raw.items()}
print('snapshots', len(src))
patches = {}
for row in changes.strip().splitlines():
    project, commit, anchor = row.split(maxsplit=2)
    repo = repos.get(project, repos['F'])
    key = commit[:12] + '.patch'
    patch = load(key, f'https://github.com/{repo}/commit/{commit}.patch')
    assert patch.startswith(f'From {commit} '.encode()), key
    patches[key] = patch.split(b'diff --git ', 1)[1]
    filename = {'L': 'virtio_net.c', 'F': 'if_vtnet.c', 'O': 'if_vio.c', 'P': 'virtio_balloon.c'}[project]
    diff, = (d for d in patch.decode().split('diff --git a/') if d.split(' ')[0].endswith('/' + filename))
    marker, needle = anchor[0], anchor[1:]
    hits = [line for line in diff.splitlines() if line.startswith(marker) and needle in line]
    assert hits, (commit, anchor)
    print(project, commit[:12], hits[0])
check(patches, '3e81cf9869aa0f8d3c9edf75aa6ea86c4cac5d4b5fcfc5866b728129efd894a6')
print('patches', len(patches))


def macros(key, kind):
    rows = re.findall(r'^#define\s+VIRTIO_BALLOON_' + kind + r'_(\w+)[ \t]+(0x[0-9a-f]+|\d+)\b', src[key], re.M)
    result = {name: int(v, 0) for name, v in rows}
    assert len(result) == len(rows)
    return result


def writers(key):
    # Capture call sites, not preprocessor reachability or run-time values.
    rows = re.findall(r'VIRTIO_BALLOON_S_(\w+),\s*([^;]*?)\);', src[key])
    assert len(rows) == len(dict(rows))
    return dict(rows)


tex = src['desc.tex']
features = {k: int(v) for k, v in re.findall(r'\\item\[\s*VIRTIO_BALLOON_F_(\w+)\s*\((\d+)\)', tex)}
assert len(features) == 6
assert macros('linux.h', 'F') == {k.removeprefix('PAGE_') if v == 5 else k: v for k, v in features.items()}
assert macros('bsd.h', 'F') == {k: 1 << v for k, v in features.items() if v < 3}
print('bits', features, 'queues', re.findall(r'\\item\[(\d+)\] (\w+)', tex))
fields = re.findall(r'\ble32 (\w+);', tex)
assert fields == ['num_pages', 'actual', 'free_page_hint_cmd_id', 'poison_val']
assert re.findall(r'^\s*uint32_t (\w+);', src['bsd.h'], re.M) == fields[:2]
assert re.findall(r'^\s*__le32 (\w+);', src['linux.h'], re.M) == fields[:3] + ['free_page_report_cmd_id', fields[3]]
tags = macros('desc.tex', 'S')
assert len(tags) == 10 and tags == macros('12.tex', 'S')
for name, code, count in [('linux', 'linux.c', 16), ('bsd', 'bsd.c', 8)]:
    declared = macros(name + '.h', 'S')
    limit = declared.pop('NR')
    assert tags.items() <= declared.items() and sorted(declared.values()) == list(range(limit))
    written = writers(code)
    assert sorted(declared[k] for k in written) == list(range(count))
    for tag in sorted(declared, key=declared.get):
        print(name, declared[tag], tag, written.get(tag, 'not emitted'), 'spec' if tag in tags else 'extra')
for file in ('12.tex', 'desc.tex'):
    text = ' '.join(src[file].split())
    assert '10-byte entries' in text and 'multiple of 6 bytes' in text
    assert 'MUST supply the same subset' in text and text.count('less than or equal to the actual') == 2
assert 'VIRTIO_NET_F_MQ(22)' in src['net.tex']
for key, tokens in {
    'L-virtio_net.c': ['vi->curr_queue_pairs = num_online_cpus()', 'skb_record_rx_queue', 'napi_gro_receive'],
    'L-skbuff.h': ['skb->queue_mapping = rx_queue + 1;', 'return skb->queue_mapping - 1;'],
    'L-dev.c': ['hash = skb_get_rx_queue(skb);', 'hash -= qcount;'],
    'F-if_vtnet.c': ['sc->vtnet_req_vq_pairs = req;', 'm->m_pkthdr.flowid % npairs', 'curcpu % npairs'],
    'O-if_vio.c': ['va->va_nintr > 3', 'MIN(va->va_nintr - 2, IF_MAX_VECTORS)', 'vioq->viq_ifiq->ifiq_idx'],
    'O-ifq.c': ['len > ifiq_maxlen_drop', 'len > ifiq_maxlen_return', 'return (flow % nqueues);'],
}.items():
    assert all(t in src[key] for t in tokens), key


# Reuse the three original C bodies; mock only the VM environment and page macros.
def function(key, signature):
    start = src[key].index(signature)
    return src[key][start:src[key].index('\n}', start) + 2]


def execute(c, inputs=''):
    with TemporaryDirectory(dir='/var/tmp') as d:
        exe = Path(d) / 'check'
        subprocess.run(['clang', '-std=c11', '-x', 'c', '-', '-o', exe], input=c, text=True, check=True, cwd=d)
        return subprocess.check_output([exe], input=inputs, text=True).splitlines()


if args.cc:
    before = function('pre.c', 'static uint64_t\nvtballoon_mem_available(').replace('vtballoon_mem_available', 'before')
    after = function('bsd.c', 'static uint64_t\nvtballoon_mem_available(')
    linux = function('mm.c', 'long si_mem_available(')
    c = '''#include <stdio.h>
#include <stdint.h>
typedef unsigned long u_long;
typedef unsigned int u_int;
_Static_assert(sizeof(long)==8 && sizeof(u_int)==4, "LP64 required");
#define __unused
struct vtballoon_softc;
struct { u_int v_free_target, v_inactive_target; } vm_cnt;
static u_int f, i;
#define vm_free_count() (f)
#define vm_inactive_count() (i)
#define PAGE_SHIFT 12
#define PAGE_SIZE (1 << PAGE_SHIFT)
#define ptoa(x) ((x) << PAGE_SHIFT)
struct zone { unsigned long low; } single;
#define for_each_zone(z) for ((z)=&single; (z); (z)=0)
#define low_wmark_pages(z) ((z)->low)
#define min(x,y) ((x)<(y)?(x):(y))
#define global_zone_page_state(x) ((unsigned long)f)
#define global_node_page_state(x) (x)
#define global_node_page_state_pages(x) (x)
unsigned long totalreserve_pages, NR_ACTIVE_FILE, NR_INACTIVE_FILE;
unsigned long NR_SLAB_RECLAIMABLE_B, NR_KERNEL_MISC_RECLAIMABLE;
''' + before + '\n' + after + '\n' + linux + r'''
int main(void) {
    while (scanf("%u%u%u%u%lu", &f, &vm_cnt.v_free_target, &i,
                 &vm_cnt.v_inactive_target, &NR_SLAB_RECLAIMABLE_B) == 5) {
        totalreserve_pages = vm_cnt.v_free_target;
        NR_INACTIVE_FILE = i;
        single.low = vm_cnt.v_inactive_target;
        printf("%lu %lu %ld\n", (u_long)before(NULL), (u_long)vtballoon_mem_available(), si_mem_available());
    }
}
'''
    samples = list(product(range(4), repeat=5))
    inputs = ''.join(' '.join(map(str, x)) + '\n' for x in samples)
    rows = execute(c, inputs)
    mismatch = []
    signatures = [[], [], []]
    for (f, t, i, j, k), row in zip(samples, rows, strict=True):
        old, new, guest = map(int, row.split())
        assert old == 4096 * max(0, f-t + max(0, i-j))
        assert new == 4096 * (max(0, f-t) + max(0, i-j))
        assert guest == max(0, f-t + i-min(i//2, j) + k-min(k//2, j))
        for column, answer in zip(signatures, (old, new, guest * 4096), strict=True):
            column.append(answer)
        if old != new and k == 0:
            mismatch.append((f, t, i, j))
    assert len(mismatch) == 36
    groups, key = distinguish(signatures)
    assert len(groups) == 3 and len(key) == 1
    print('C: 3 bodies ×', len(rows), 'inputs; PR4 vs PR5:', len(mismatch), '/256 unique BSD cases')
    print('C: separating input', samples[key[0]], [r[key[0]] for r in signatures], 'bytes')

    # Force the metadata-preserving branches. The rest of the TX path is deliberately absent.
    getters = '\n'.join(function('L-skbuff.h', sig) for sig in (
        'static inline void skb_record_rx_queue(', 'static inline u16 skb_get_rx_queue(',
        'static inline bool skb_rx_queue_recorded('))
    hashed = function('L-dev.c', 'static u16 skb_tx_hash(')
    branch = hashed[hashed.index('if (skb_rx_queue_recorded(skb))'):hashed.index('return (u16) reciprocal_scale')]
    tx = function('F-if_vtnet.c', 'static int\nvtnet_txq_mq_start(')
    choice = tx[tx.index('if (M_HASHTYPE_GET(m)'):tx.index('txq = &sc->vtnet_txqs[i]')]
    priq = function('O-ifq.c', 'unsigned int\npriq_idx(')
    network = '''#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
typedef uint16_t u16;
struct sk_buff { u16 queue_mapping; };
struct mbuf { struct { unsigned flowid; uint16_t ph_flowid, csum_flags; } m_pkthdr; };
#define M_FLOWID 0x4000
#define M_HASHTYPE_GET(m) ((m)->m_pkthdr.csum_flags)
#define M_HASHTYPE_NONE 0
#define ISSET(x,y) ((x) & (y))
#define DEBUG_NET_WARN_ON_ONCE(x) assert(!(x))
#define unlikely(x) (x)
''' + getters + priq + '''
int pick_linux(struct sk_buff *skb, unsigned qcount) {
    unsigned hash, qoffset = 0;
''' + branch + '''
    return -1; /* not testing hash fallback */
}
int pick_freebsd(struct mbuf *m, int npairs, int curcpu) {
    int i;
''' + choice + r'''
    return i;
}
int main(void) {
    for (unsigned r=0; r<32; r++) for (unsigned n=1; n<=32; n++) {
        struct sk_buff skb = {0};
        struct mbuf m = {{r,r,M_FLOWID}};
        skb_record_rx_queue(&skb, r);
        printf("%d %d %u ", pick_linux(&skb,n), pick_freebsd(&m,n,1), priq_idx(n,&m));
        m.m_pkthdr.csum_flags = 0;
        printf("%u\n", priq_idx(n,&m));
        assert(priq_idx(n,&m)==0 && pick_freebsd(&m,n,1)==1%n);
    }
}
'''
    tx_rows = execute(network)
    for (index, n), row in zip(product(range(32), range(1, 33)), tx_rows, strict=True):
        assert list(map(int, row.split())) == [index % n] * 3 + [0]
    print('TX C: three tagged branches ×', len(tx_rows), '; no-tag controls: two BSDs')

    if args.rust:
        # Cross-check observable results, not ABI, layout, allocation or live kernel counters.
        rust = Path(__file__).with_name('idioms.rs').read_text(encoding='utf-8') + '''
fn main() {
    for f in 0..4 { for t in 0..4 { for i in 0..4 { for j in 0..4 {
        println!("{}", available_bytes(f,t,i,j));
    }}}}
    for i in 0..32 { for n in 1..=32 {
        let width = NonZeroU32::new(n).unwrap();
        println!("{} {}", tx_queue(Some(i), width), tx_queue(None, width));
    }}
}
'''
        with TemporaryDirectory(dir='/var/tmp') as d:
            exe = Path(d) / 'compare'
            subprocess.run(['rustc', '--edition=2024', '-Dwarnings', '-', '-o', exe],
                           input=rust, text=True, cwd=d, check=True)
            lines = subprocess.check_output([exe], cwd=d, text=True).splitlines()
        assert lines[:256] == [r.split()[1] for r in rows[::4]]
        assert lines[256:] == [' '.join(r.split()[2:]) for r in tx_rows]
        print('Rust vs C: 256 AVAIL + 1024 tagged + 1024 untagged selections')
