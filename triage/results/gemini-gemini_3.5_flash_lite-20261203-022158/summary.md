# LLM triage: gemini / gemini-3.5-flash-lite

| Fault type | Incidents | Type correct | Type + location correct | Diagnoser |
|---|---|---|---|---|
| bgp-filter-block | 5 | 4/5 | 4/5 | 5/5 |
| bgp-wrong-remote-as | 5 | 5/5 | 5/5 | 5/5 |
| ldp-disabled | 5 | 5/5 | 4/5 | 5/5 |
| link-down | 5 | 5/5 | 0/5 | 5/5 |
| link-latency | 5 | 4/5 | 4/5 | 5/5 |
| link-loss | 5 | 3/5 | 3/5 | 5/5 |
| ospf-area-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-auth-mismatch | 5 | 5/5 | 4/5 | 5/5 |
| ospf-duplicate-router-id | 5 | 2/5 | 2/5 | 5/5 |
| ospf-hello-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-mtu-mismatch | 5 | 5/5 | 5/5 | 5/5 |
| ospf-network-type-mismatch | 5 | 1/5 | 0/5 | 5/5 |

**Accuracy: 41/60 incidents correct (68%); fault type alone 49/60.**
Grounding: 230/243 quoted lines (95%) appear verbatim in the evidence.
Unparseable replies: 0. Median time per incident: 1.1 s.

Misses:

- 20261124-162422-link-down: truth link-down @ p3:eth2; answered link-down @ p1:eth2
- 20261124-162630-link-loss: truth link-loss @ p1:eth3; answered bgp-wrong-remote-as @ a-edge>10.100.101.1
- 20261124-162848-ospf-auth-mismatch: truth ospf-auth-mismatch @ a-core1:eth2; answered ospf-auth-mismatch @ a-acc1:eth1
- 20261124-163347-ospf-network-type-mismatch: truth ospf-network-type-mismatch @ a-core2:eth2; answered ospf-area-mismatch @ a-core2:eth2
- 20261124-164126-link-down: truth link-down @ a-acc2:eth1; answered link-down @ a-core2:eth2
- 20261124-164731-ospf-duplicate-router-id: truth ospf-duplicate-router-id @ a-acc1=id-of-a-core1; answered ospf-area-mismatch @ a-acc1:eth1
- 20261124-165108-ospf-network-type-mismatch: truth ospf-network-type-mismatch @ a-acc2:eth1; answered ospf-area-mismatch @ a-acc2:eth1
- 20261201-072829-link-down: truth link-down @ a-core1:eth2; answered link-down @ a-acc1:eth1
- 20261201-073419-ospf-duplicate-router-id: truth ospf-duplicate-router-id @ a-core1=id-of-a-core2; answered ospf-area-mismatch @ a-core1:eth1
- 20261201-073751-ospf-network-type-mismatch: truth ospf-network-type-mismatch @ b-r1:eth1; answered ospf-network-type-mismatch @ b-edge:eth1
- 20261201-073856-bgp-filter-block: truth bgp-filter-block @ p3:CUST-B:10.16.0.0/12; answered ldp-disabled @ a-edge:eth3
- 20261201-074742-ldp-disabled: truth ldp-disabled @ p1:eth1; answered ldp-disabled @ p1:eth2
- 20261201-074840-link-down: truth link-down @ b-r1:eth1; answered link-down @ b-edge:eth1
- 20261201-075012-link-latency: truth link-latency @ isp:eth3; answered link-loss @ b-edge:eth3
- 20261201-075841-ospf-network-type-mismatch: truth ospf-network-type-mismatch @ a-core1:eth2; answered ldp-disabled @ p1:eth3
- 20261201-080634-link-down: truth link-down @ a-acc1:eth1; answered link-down @ a-core1:eth2
- 20261201-080904-link-loss: truth link-loss @ a-acc1:eth2; answered ldp-disabled @ a-edge:eth3
- 20261201-081233-ospf-duplicate-router-id: truth ospf-duplicate-router-id @ a-acc1=id-of-a-core1; answered ospf-area-mismatch @ a-acc1:eth1
- 20261201-081602-ospf-network-type-mismatch: truth ospf-network-type-mismatch @ a-core1:eth2; answered ldp-disabled @ a-edge:eth3
