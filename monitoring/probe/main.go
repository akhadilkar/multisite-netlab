// netlab-probe measures round-trip time and loss to other lab hosts and exposes the
// results in Prometheus format. Each instance also answers other probes (UDP echo),
// so one binary on each site's host gives a two-way view of the inter-site path.
//
// Standard library only: one static binary, copied into the Alpine host containers.
//
//	netlab-probe -name h1 -targets hb1=10.16.10.10:7007,inet=203.0.113.10:7007
package main

import (
	"encoding/binary"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"sort"
	"strings"
	"sync"
	"time"
)

// Upper bounds of the RTT histogram, in seconds.
var buckets = []float64{0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1}

type stats struct {
	sent, received uint64
	lastRTT        float64
	bucketCounts   []uint64 // cumulative counts are computed when exporting
	rttSum         float64
}

type registry struct {
	mu     sync.Mutex
	source string
	byName map[string]*stats
}

func (r *registry) record(target string, rtt time.Duration, ok bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	s := r.byName[target]
	s.sent++
	if !ok {
		return
	}
	sec := rtt.Seconds()
	s.received++
	s.lastRTT = sec
	s.rttSum += sec
	for i, b := range buckets {
		if sec <= b {
			s.bucketCounts[i]++
			break
		}
	}
}

// ServeHTTP writes the Prometheus text exposition format.
func (r *registry) ServeHTTP(w http.ResponseWriter, _ *http.Request) {
	r.mu.Lock()
	defer r.mu.Unlock()
	names := make([]string, 0, len(r.byName))
	for n := range r.byName {
		names = append(names, n)
	}
	sort.Strings(names)
	var b strings.Builder
	label := func(t string) string { return fmt.Sprintf(`source=%q,target=%q`, r.source, t) }

	b.WriteString("# HELP netlab_probe_sent_total Probe packets sent.\n# TYPE netlab_probe_sent_total counter\n")
	for _, n := range names {
		fmt.Fprintf(&b, "netlab_probe_sent_total{%s} %d\n", label(n), r.byName[n].sent)
	}
	b.WriteString("# HELP netlab_probe_received_total Probe replies received in time.\n# TYPE netlab_probe_received_total counter\n")
	for _, n := range names {
		fmt.Fprintf(&b, "netlab_probe_received_total{%s} %d\n", label(n), r.byName[n].received)
	}
	b.WriteString("# HELP netlab_probe_last_rtt_seconds RTT of the latest answered probe.\n# TYPE netlab_probe_last_rtt_seconds gauge\n")
	for _, n := range names {
		fmt.Fprintf(&b, "netlab_probe_last_rtt_seconds{%s} %g\n", label(n), r.byName[n].lastRTT)
	}
	b.WriteString("# HELP netlab_probe_rtt_seconds Round-trip time of answered probes.\n# TYPE netlab_probe_rtt_seconds histogram\n")
	for _, n := range names {
		s := r.byName[n]
		var cum uint64
		for i, ub := range buckets {
			cum += s.bucketCounts[i]
			fmt.Fprintf(&b, "netlab_probe_rtt_seconds_bucket{%s,le=\"%g\"} %d\n", label(n), ub, cum)
		}
		fmt.Fprintf(&b, "netlab_probe_rtt_seconds_bucket{%s,le=\"+Inf\"} %d\n", label(n), s.received)
		fmt.Fprintf(&b, "netlab_probe_rtt_seconds_sum{%s} %g\n", label(n), s.rttSum)
		fmt.Fprintf(&b, "netlab_probe_rtt_seconds_count{%s} %d\n", label(n), s.received)
	}
	w.Header().Set("Content-Type", "text/plain; version=0.0.4")
	_, _ = w.Write([]byte(b.String()))
}

// echo answers every UDP packet with an identical one, so other probes can measure RTT.
func echo(addr string) {
	conn, err := net.ListenPacket("udp", addr)
	if err != nil {
		log.Fatalf("echo listener: %v", err)
	}
	buf := make([]byte, 64)
	for {
		n, from, err := conn.ReadFrom(buf)
		if err == nil {
			_, _ = conn.WriteTo(buf[:n], from)
		}
	}
}

// probe sends one numbered packet per interval and waits up to timeout for its echo.
func probe(r *registry, name, addr string, interval, timeout time.Duration) {
	var seq uint64
	for {
		start := time.Now()
		seq++
		ok, rtt := once(addr, seq, timeout)
		r.record(name, rtt, ok)
		if wait := interval - time.Since(start); wait > 0 {
			time.Sleep(wait)
		}
	}
}

func once(addr string, seq uint64, timeout time.Duration) (bool, time.Duration) {
	conn, err := net.Dial("udp", addr)
	if err != nil {
		return false, 0
	}
	defer conn.Close()
	msg := make([]byte, 8)
	binary.BigEndian.PutUint64(msg, seq)
	start := time.Now()
	if _, err := conn.Write(msg); err != nil {
		return false, 0
	}
	_ = conn.SetReadDeadline(start.Add(timeout))
	buf := make([]byte, 64)
	for {
		n, err := conn.Read(buf)
		if err != nil {
			return false, 0 // timeout or ICMP unreachable: counts as lost
		}
		if n >= 8 && binary.BigEndian.Uint64(buf[:8]) == seq {
			return true, time.Since(start)
		}
	}
}

func main() {
	name := flag.String("name", "probe", "name of this probe (the 'source' label)")
	targets := flag.String("targets", "", "comma-separated name=host:port list to probe")
	echoAddr := flag.String("echo", ":7007", "UDP address to answer other probes on")
	listen := flag.String("listen", ":9101", "HTTP address for /metrics")
	interval := flag.Duration("interval", 500*time.Millisecond, "time between probes to one target")
	timeout := flag.Duration("timeout", time.Second, "how long to wait for an echo")
	flag.Parse()

	reg := &registry{source: *name, byName: map[string]*stats{}}
	go echo(*echoAddr)
	for _, t := range strings.Split(*targets, ",") {
		if t == "" {
			continue
		}
		parts := strings.SplitN(t, "=", 2)
		if len(parts) != 2 {
			log.Fatalf("bad target %q, want name=host:port", t)
		}
		reg.byName[parts[0]] = &stats{bucketCounts: make([]uint64, len(buckets))}
		go probe(reg, parts[0], parts[1], *interval, *timeout)
	}
	http.Handle("/metrics", reg)
	log.Printf("%s: probing %d targets, echo on %s, metrics on %s", *name, len(reg.byName), *echoAddr, *listen)
	log.Fatal(http.ListenAndServe(*listen, nil))
}
