# LLM triage: ollama / qwen3:8b

| Fault type | Incidents | Type correct | Type + location correct | Diagnoser |
|---|---|---|---|---|
| bgp-filter-block | 2 | 0/2 | 0/2 | 2/2 |
| bgp-wrong-remote-as | 2 | 0/2 | 0/2 | 2/2 |
| ldp-disabled | 2 | 0/2 | 0/2 | 2/2 |
| link-down | 2 | 0/2 | 0/2 | 2/2 |
| link-latency | 2 | 0/2 | 0/2 | 2/2 |
| link-loss | 2 | 0/2 | 0/2 | 2/2 |
| ospf-area-mismatch | 2 | 2/2 | 2/2 | 2/2 |
| ospf-auth-mismatch | 2 | 0/2 | 0/2 | 2/2 |
| ospf-duplicate-router-id | 1 | 0/1 | 0/1 | 1/1 |
| ospf-hello-mismatch | 1 | 0/1 | 0/1 | 1/1 |
| ospf-mtu-mismatch | 1 | 1/1 | 1/1 | 1/1 |
| ospf-network-type-mismatch | 1 | 0/1 | 0/1 | 1/1 |

**Accuracy: 3/20 incidents correct (15%); fault type alone 3/20.**
Grounding: 139/181 quoted lines (77%) appear verbatim in the evidence.
Unparseable replies: 0. Median time per incident: 226.3 s.

Misses:

- 20261124-161731-bgp-filter-block: truth bgp-filter-block @ p3:CUST-B:10.16.0.0/12; answered ospf-mtu-mismatch @ a-edge:gre1
- 20261124-162204-bgp-wrong-remote-as: truth bgp-wrong-remote-as @ a-edge>198.51.100.1(isp); answered ospf-hello-mismatch @ a-edge:gre1
- 20261124-162315-ldp-disabled: truth ldp-disabled @ p3:eth1; answered ospf-area-mismatch @ a-edge:eth1
- 20261124-162422-link-down: truth link-down @ p3:eth2; answered ospf-hello-mismatch @ p1:eth2
- 20261124-162532-link-latency: truth link-latency @ p3:eth1; answered ospf-hello-mismatch @ a-edge:eth3
- 20261124-162630-link-loss: truth link-loss @ p1:eth3; answered ospf-area-mismatch @ a-edge:eth3
- 20261124-162848-ospf-auth-mismatch: truth ospf-auth-mismatch @ a-core1:eth2; answered ospf-hello-mismatch @ a-core1:eth2
- 20261124-162953-ospf-duplicate-router-id: truth ospf-duplicate-router-id @ a-core2=id-of-a-core1; answered ospf-area-mismatch @ a-core1:eth2
- 20261124-163129-ospf-hello-mismatch: truth ospf-hello-mismatch @ a-core2:eth2; answered ospf-area-mismatch @ a-core2:eth2
- 20261124-163347-ospf-network-type-mismatch: truth ospf-network-type-mismatch @ a-core2:eth2; answered ospf-area-mismatch @ a-edge:eth1
- 20261124-163459-bgp-filter-block: truth bgp-filter-block @ p1:CUST-A:10.0.0.0/12; answered ospf-area-mismatch @ a-edge:eth1
- 20261124-163602-bgp-wrong-remote-as: truth bgp-wrong-remote-as @ p3>10.100.102.2(site-b); answered ospf-hello-mismatch @ p3:eth2
- 20261124-164027-ldp-disabled: truth ldp-disabled @ p1:eth1; answered ospf-area-mismatch @ a-edge:eth1
- 20261124-164126-link-down: truth link-down @ a-acc2:eth1; answered ospf-area-mismatch @ a-core2:eth2
- 20261124-164258-link-latency: truth link-latency @ p2:eth1; answered ospf-hello-mismatch @ a-edge:eth3
- 20261124-164357-link-loss: truth link-loss @ p1:eth3; answered ospf-area-mismatch @ a-edge:eth3
- 20261124-164617-ospf-auth-mismatch: truth ospf-auth-mismatch @ a-core1:eth2; answered ospf-hello-mismatch @ a-core1:eth2
