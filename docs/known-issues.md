# Known issues

## FRR 10.7.1: ospfd segfault on an ABR (worked around by pinning 10.6.2)

- **Symptom:** ospfd on a-core2 (ABR, area 0/2, BDR on a shared segment) crash-looped
  about 5 s after start; watchfrr restarted it with exponential backoff.
- **Evidence:** crashlog showed `signal 11 (si_addr 0x0)` (null-pointer dereference) in
  `ospf_spf_calculate_schedule_worker` and `ospf_abr_task_timer`.
- **Ruled out:** configuration (diff against the healthy ABR a-core1 showed only the
  expected per-router values), L2/L3 connectivity, bridge port state.
- **Resolution:** pinned `quay.io/frrouting/frr:10.6.2`; all ospfd processes stable,
  full inter-area reachability verified with ping and traceroute.
