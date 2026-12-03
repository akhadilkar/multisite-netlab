# LLM triage: ollama / qwen3:8b

| Fault type | Incidents | Type correct | Type + location correct | Diagnoser |
|---|---|---|---|---|
| bgp-filter-block | 1 | 0/1 | 0/1 | 1/1 |
| bgp-wrong-remote-as | 1 | 0/1 | 0/1 | 1/1 |
| ldp-disabled | 1 | 0/1 | 0/1 | 1/1 |

**Accuracy: 0/3 incidents correct (0%); fault type alone 0/3.**
Grounding: 10/12 quoted lines (83%) appear verbatim in the evidence.
Unparseable replies: 0. Median time per incident: 127.5 s.

Misses:

- 20261124-161731-bgp-filter-block: truth bgp-filter-block @ p3:CUST-B:10.16.0.0/12; answered link-latency @ a-edge:gre1
- 20261124-162204-bgp-wrong-remote-as: truth bgp-wrong-remote-as @ a-edge>198.51.100.1(isp); answered ospf-hello-mismatch @ a-edge:eth2
- 20261124-162315-ldp-disabled: truth ldp-disabled @ p3:eth1; answered ospf-network-type-mismatch @ a-core1:eth2
