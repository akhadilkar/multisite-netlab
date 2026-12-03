# LLM triage: gemini / gemini-4-hydrogen

| Fault type | Incidents | Type correct | Type + location correct | Diagnoser |
|---|---|---|---|---|
| bgp-filter-block | 5 | 5/5 | 5/5 | 5/5 |
| bgp-wrong-remote-as | 5 | 5/5 | 5/5 | 5/5 |
| ldp-disabled | 5 | 5/5 | 5/5 | 5/5 |
| link-down | 5 | 5/5 | 5/5 | 5/5 |
| link-latency | 5 | 5/5 | 5/5 | 5/5 |
| link-loss | 5 | 5/5 | 4/5 | 5/5 |
| ospf-area-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-auth-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-duplicate-router-id | 5 | 5/5 | 5/5 | 5/5 |
| ospf-hello-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-mtu-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-network-type-mismatch | 5 | 5/5 | 5/5 | 5/5 |

**Accuracy: 59/60 incidents correct (98%); fault type alone 60/60.**
Grounding: 268/268 quoted lines (100%) appear verbatim in the evidence.
Unparseable replies: 0. Median time per incident: 6.4 s.

Misses:

- 20261201-080904-link-loss: truth link-loss @ a-acc1:eth2; answered link-loss @ a-core1:eth1
