# Capacity, reliability and operating cost

Define the operation, user-visible objective and expected growth. If the target is unknown, label the assumption and identify the observation that could change the decision. Avoid invented service levels.

1. **Size the work.** Vary records per office, active offices, concurrent users, payload size and bursts independently. Trace work per action, including calls per item, retries, background jobs and fan-out. Record which limit is shared across offices.
2. **Measure a baseline.** Use representative test data on an authorized isolated target. Record revision, scenario, client, dataset, concurrency, warm-up, duration and sample count. Compare throughput, latency distribution, errors, queue age, CPU, memory, pool waits and I/O as relevant. Check the load generator itself. A high percentile from too few observations is weak evidence.
3. **Diagnose saturation.** Separate client, API, queue and database time. Compare normal and peak load. Test recovery after the burst, downstream delay and a bounded retry. Verify correctness alongside speed, especially duplicate effects, data consistency and fair access for other offices.
4. **Compare remedies.** Prefer the smallest change supported by measurements. Include memory, write amplification, storage retention, invalidation, operational effort and failure modes. Distinguish moving a bottleneck from reducing it.
5. **Make it observable.** Suggest a bounded metric or trace at the missing boundary, with an owner and a response. Use safe correlation fields. Keep tokens, personal data and raw payloads out of telemetry. Avoid per-user and per-record metric labels.

Use existing measurements first. Review alone grants no permission to run load against live services, export data or purchase capacity. If testing is unavailable, report the exact missing comparison and continue unaffected work.

Optional reading: [Rust profiling](https://github.com/po4yka/rust-skills/blob/v0.7.0/skills/rust-performance/SKILL.md), [Rust observability](https://github.com/po4yka/rust-skills/blob/v0.7.0/skills/rust-observability/SKILL.md) and [Grafana k6 scenario design](https://github.com/grafana/skills/blob/main/skills/grafana-k6/k6-perf-test-website/SKILL.md).
