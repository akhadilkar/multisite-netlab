# 12 · Monitoring: Prometheus, Grafana and a Go latency/loss probe

## Goal

Validation and diagnosis are things I *run*. Monitoring is what *keeps running*: a continuous record
of the network's health, so a fault shows up on a dashboard within seconds and its history can be
looked at afterwards.

![Grafana dashboard during a latency fault and then a loss fault](img/dashboard-faults.png)

*The dashboard while I injected 100 ms latency, then 40% loss, on p2:eth1 (a backbone link). The fault
panel at the top right reads the injector's state, and is hidden during blind tests.*

## Concepts

### Metrics and Prometheus
A **metric** is a number with a name and labels, sampled over time, for example
`netlab_bgp_session_up{router="a-edge",peer="10.100.101.1",desc="backbone-p1"} 1`. **Prometheus** is a time-series
database that **pulls** ("scrapes") metrics from HTTP endpoints every few seconds. Programs that expose
those endpoints are called **exporters**.

### Counters, gauges, histograms
- **Gauge:** a value that goes up and down (failing checks right now).
- **Counter:** only goes up (packets sent); graphs use its *rate* (`rate(x[1m])`).
- **Histogram:** counts observations into buckets (RTT ≤ 1 ms, ≤ 2.5 ms, …). Percentiles like p95 are
  *estimated* from the buckets — which caused one of the surprises below.

### Grafana
Draws dashboards from Prometheus queries. Here its data source and dashboard are **provisioned from
files** in the repo, so `monitoring/up.sh` recreates the exact same dashboard every time.

### Active probing
Counting interface errors tells you little about whether users can reach things. An **active probe**
sends its own test packets and measures what comes back. That is what the Go probe does.

**To go deeper:** [Prometheus "Concepts" and "Metric types"](https://prometheus.io/docs/concepts/metric_types/);
[histograms and summaries](https://prometheus.io/docs/practices/histograms/) (explains the bucket
error); Grafana's *"Provision Grafana"* docs; [A Tour of Go](https://go.dev/tour/);
video search *"Prometheus Grafana tutorial"*.
**Practice:** in the Prometheus UI (port 9090), graph `netlab_checks{status="fail"}`, then inject a fault
and watch it change.

## How it works

```mermaid
flowchart LR
    subgraph vm ["Linux VM"]
        exp["exporter.py :9200<br/>runs the validator every 15 s<br/>+ interface counters"]
        prom["Prometheus :9090"]
        graf["Grafana :3000"]
    end
    subgraph lab ["the lab"]
        h1["h1: netlab-probe :9101"]
        hb1["hb1: netlab-probe :9101"]
        inet["inet: echo only"]
    end
    h1 <-->|"UDP echo every 500 ms"| hb1
    h1 --> inet
    hb1 --> inet
    prom -->|scrape 15 s| exp
    prom -->|scrape 5 s| h1
    prom -->|scrape 5 s| hb1
    graf --> prom
```

- **`monitoring/exporter.py`** (Python, `prometheus_client`): every 15 s it runs the full validation and
  publishes the results as metrics: checks by status and category, validation time, daemon crashes,
  BGP sessions and prefixes received, OSPF `Full` neighbors, interface state, bytes and drops. Reusing
  the validator means the dashboard and the command line can never disagree.
- **`monitoring/probe/main.go`** (Go, standard library only): sends a numbered UDP packet to each target
  every 500 ms and times the echo (1 s timeout = lost). It exposes sent and received counters, the last
  RTT and an RTT histogram. One static binary is copied into the Alpine host containers; each instance
  also answers other probes, so h1 ↔ hb1 is measured in both directions.
- **`up.sh` / `down.sh`** start and stop everything; `deploy.sh` restarts the probes after a redeploy if
  monitoring is running.

The dashboard has 12 panels: failing and passing checks, validation run time, daemon crashes, the
injected fault, probe RTT (mean and p95), probe loss, failing checks by category and right now, BGP
prefixes received, OSPF adjacencies, and interface throughput.

## Design decisions and trade-offs

- **Go for the probe:** a single static binary with no dependencies, which matters inside minimal
  containers, and Go's concurrency makes "probe several targets on a timer while serving HTTP" short.
- **UDP echo, not ICMP ping:** no root privileges or raw sockets needed, and packets are numbered, so a
  late reply is never mistaken for the current one.
- **Exporter reuses the validator** instead of re-implementing checks. Trade-off: each scrape cycle
  costs a full validation (about 2 s), which is fine at 15 s intervals but wouldn't scale to a
  large network.
- **Pinned image versions** (Prometheus v3.5.0, Grafana 12.1.0) so the setup doesn't break on its own.

## Verification

From the screenshot above:
- During **100 ms latency** on p2:eth1, inter-site RTT rose from under 1 ms to about 100 ms
  (netem delays only packets leaving that interface, so a round trip crosses it once), and the failing-check
  count rose.
- During **40% loss** on the same link, inter-site probe loss rose to 40–70%, with failing checks in
  several categories.
- Validation run time stayed around 1.9 s; no daemon crashes.

## What went wrong

1. **The p95 line showed about 240 ms for a 100 ms delay.** Not a measurement error: a histogram
   artifact. Every RTT was just above 100 ms, the boundary of a histogram bucket, and
   `histogram_quantile` interpolates linearly inside the 100–250 ms bucket. I added an exact **mean**
   (sum ÷ count) panel next to it. ([log entry 13](troubleshooting-log.md#13-a-p95-of-240-ms-for-a-100-ms-delay))
2. **40% injected loss showed peaks of 63–70%.** The lossy link also carried IS-IS, LDP and BGP,
   whose sessions flapped, causing brief full outages on top of the random loss.
   ([log entry 14](troubleshooting-log.md#14-more-loss-on-the-dashboard-than-was-injected))

## Lessons

- Know how a number is computed before trusting it on a dashboard. A percentile from buckets is an
  estimate, and the estimate can be off by more than 2× when values sit near a boundary.
- Faults in the data plane spill into the control plane. "40% loss" on a link is not 40% loss for the
  traffic that crosses it.
