# GPU Price Tracker - State Machine Diagram

## System-Level State Machine (24-Hour Cycle)

```
                                    ┌─────────────────────────────────────────────────────────────────┐
                                    │                         IDLE STATE                               │
                                    │  • Sleep in 60s intervals                                       │
                                    │  • Monitor for shutdown signal                                  │
                                    │  • Calculate next collection time                               │
                                    └───────────────────────────┬─────────────────────────────────────┘
                                                                │
                                                                │ [time >= 06:00 AM]
                                                                ▼
┌───────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                       COLLECTION STATE                                                 │
│                                                                                                        │
│  ┌──────────────┐    ┌───────────────┐    ┌──────────────────┐    ┌─────────────────┐                │
│  │ PHASE 1      │───▶│ PHASE 2       │───▶│ PHASE 3          │───▶│ PHASE 4         │                │
│  │ true_api     │    │ fast_web      │    │ medium_web       │    │ careful_web     │                │
│  │              │    │               │    │                  │    │                 │                │
│  │ AWS, Azure   │    │ RunPod, Vast  │    │ Lambda, CoreW    │    │ Vultr, DO       │                │
│  │ GCP, OCI     │    │ JarvisLabs... │    │ Verda, Nebius    │    │ Crusoe, OVH...  │                │
│  │              │    │               │    │                  │    │                 │                │
│  │ 4 workers    │    │ 6 workers     │    │ 4 workers        │    │ 3 workers       │                │
│  │ Delay: 0s    │    │ Delay: 30s    │    │ Delay: 90s       │    │ Delay: 150s     │                │
│  └──────────────┘    └───────────────┘    └──────────────────┘    └─────────────────┘                │
│                                                                                                        │
└───────────────────────────────────────────────────────────────────────────────────────────────────────┘
                                                                │
                                                                │ [all collectors complete]
                                                                ▼
                                    ┌─────────────────────────────────────────────────────────────────┐
                                    │                      VALIDATION STATE                            │
                                    │  • Real-time statistical validation                             │
                                    │  • Pricing model validation                                     │
                                    │  • Skip/Log-only modes for specific providers                   │
                                    └───────────────────────────┬─────────────────────────────────────┘
                                                                │
                                                                │ [records validated]
                                                                ▼
                                    ┌─────────────────────────────────────────────────────────────────┐
                                    │                       ANALYSIS STATE                             │
                                    │  • New instance detection (AI-powered)                          │
                                    │  • New region detection                                         │
                                    │  • Price change analysis                                        │
                                    │  • Email alerts → admin@example.com                      │
                                    └───────────────────────────┬─────────────────────────────────────┘
                                                                │
                                                                │ [analysis complete]
                                                                ▼
                                    ┌─────────────────────────────────────────────────────────────────┐
                                    │                     HEALTH CHECK STATE                           │
                                    │  • Claude Code analyzes logs (last 90 min)                      │
                                    │  • Generates HTML report                                        │
                                    │  • Email → admin@example.com                                 │
                                    └───────────────────────────┬─────────────────────────────────────┘
                                                                │
                                                                │ [health check complete]
                                                                ▼
                                    ┌─────────────────────────────────────────────────────────────────┐
                                    │                      REPORTING STATE                             │
                                    │  @ 8:00 AM (cron: daily_workflow.sh)                            │
                                    │  • Comprehensive daily report                                   │
                                    │  • AWS spot history report                                      │
                                    │  • GPU market MoM report                                        │
                                    └───────────────────────────┬─────────────────────────────────────┘
                                                                │
                                                                │ [reports sent]
                                                                ▼
                                                    ┌───────────────────────┐
                                                    │    Back to IDLE       │
                                                    │   (wait 24 hours)     │
                                                    └───────────────────────┘
```

---

## Per-Collector State Machine

```
                    ┌─────────────────────────────────────────────────────────────────────┐
                    │                          INITIAL                                     │
                    │                    (collector selected)                              │
                    └──────────────────────────────┬──────────────────────────────────────┘
                                                   │
                                                   ▼
                    ┌─────────────────────────────────────────────────────────────────────┐
                    │                    DEDUPLICATION CHECK                               │
                    │               has_collected_today(provider)?                         │
                    └───────────────────┬─────────────────────────┬───────────────────────┘
                                        │                         │
                           [YES - already ran]           [NO - needs collection]
                                        │                         │
                                        ▼                         ▼
            ┌───────────────────────────────────┐   ┌─────────────────────────────────────┐
            │             SKIPPED               │   │           RATE LIMITING              │
            │   status = 'skipped'              │   │   Apply per-provider delay           │
            │   (exit collector)                │   │   (0s - 5s based on config)          │
            └───────────────────────────────────┘   └──────────────────┬──────────────────┘
                                                                       │
                                                                       ▼
                                                   ┌─────────────────────────────────────┐
                                                   │            COLLECTING                │
                                                   │   status = 'started'                 │
                                                   │   Execute collector.collect_data()   │
                                                   └───────────────────┬─────────────────┘
                                                                       │
                              ┌────────────────────────────────────────┼────────────────────────────────────────┐
                              │                                        │                                        │
                      [Exception]                              [Empty Result]                            [Data Returned]
                              │                                        │                                        │
                              ▼                                        ▼                                        ▼
               ┌──────────────────────────┐           ┌──────────────────────────┐           ┌──────────────────────────┐
               │      RETRY LOGIC         │           │    FAILURE DETECTION     │           │      VALIDATING          │
               │  attempt < max_retries?  │           │  is_significant_failure? │           │  Apply 3-tier validation │
               └────────────┬─────────────┘           └────────────┬─────────────┘           └────────────┬─────────────┘
                            │                                      │                                      │
                ┌───────────┴───────────┐              ┌───────────┴───────────┐              ┌───────────┴───────────┐
                │                       │              │                       │              │                       │
            [YES]                   [NO]           [YES]                   [NO]           [PASS]                 [FAIL]
                │                       │              │                       │              │                       │
                ▼                       ▼              ▼                       ▼              ▼                       ▼
    ┌─────────────────┐     ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐
    │  BACKOFF WAIT   │     │     FAILED      │  │     FAILED      │  │    NO_DATA      │ │   INSERTING     │ │    REJECTED     │
    │  sleep(5*2^n)   │     │  status='failed'│  │  Email alert    │  │ status='no_data'│ │ Write to DB     │ │  Log warning    │
    │  then retry     │     │  Log error      │  │  sent           │  │ Expected empty  │ │ Dedupe by key   │ │  Skip record    │
    └─────────────────┘     └─────────────────┘  └─────────────────┘  └─────────────────┘ └────────┬────────┘ └─────────────────┘
                                                                                                   │
                                                                                                   ▼
                                                                                       ┌─────────────────────┐
                                                                                       │      COMPLETED      │
                                                                                       │  status='completed' │
                                                                                       │  + record_count     │
                                                                                       └─────────────────────┘
```

---

## Validation State Machine

```
                              ┌─────────────────────────────────────┐
                              │          RECORD RECEIVED            │
                              │     (from collector)                │
                              └──────────────────┬──────────────────┘
                                                 │
                                                 ▼
                              ┌─────────────────────────────────────┐
                              │       SKIP VALIDATION CHECK         │
                              │  _should_skip_validation(record)?   │
                              └────────────┬────────────────────────┘
                                           │
                      ┌────────────────────┼────────────────────┐
                      │                    │                    │
                  [Azure               [AWS since           [All Others]
                  Reserved]            Jan 2026]                │
                      │                    │                    │
                      ▼                    ▼                    ▼
        ┌───────────────────┐  ┌───────────────────┐  ┌───────────────────┐
        │   BYPASS MODE     │  │  LOG-ONLY MODE    │  │  NORMAL VALIDATION│
        │                   │  │                   │  │                   │
        │ Pass directly     │  │ Run validation    │  │ Run validation    │
        │ No checks         │  │ If fail: LOG only │  │ If fail: REJECT   │
        │                   │  │ Never reject      │  │                   │
        └─────────┬─────────┘  └─────────┬─────────┘  └─────────┬─────────┘
                  │                      │                      │
                  │                      │            ┌─────────┴─────────┐
                  │                      │            │                   │
                  │                      │        [PASS]              [FAIL]
                  │                      │            │                   │
                  │                      │            │                   ▼
                  │                      │            │         ┌─────────────────┐
                  │                      │            │         │    REJECTED     │
                  │                      │            │         │ Log outlier     │
                  │                      │            │         │ Update stats    │
                  │                      │            │         │ Skip insert     │
                  │                      │            │         └─────────────────┘
                  │                      │            │
                  └──────────────────────┴────────────┴──────────────┐
                                                                     │
                                                                     ▼
                                                      ┌─────────────────────────┐
                                                      │        ACCEPTED         │
                                                      │  Insert into DB         │
                                                      │  pricing_history table  │
                                                      └─────────────────────────┘
```

---

## Collector Status States

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                              COLLECTOR STATUS REGISTRY                                           │
│                          (config/collector_status.py)                                            │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                                  │
│   OPERATIONAL STATUS                          ANALYSIS STATUS                                   │
│   ══════════════════                          ═══════════════                                   │
│                                                                                                  │
│   ┌─────────────┐                             ┌─────────────┐                                   │
│   │   ENABLED   │ ──▶ Runs in collection      │  INCLUDED   │ ──▶ Used in reports              │
│   └─────────────┘                             └─────────────┘                                   │
│         │                                           │                                           │
│         │ (broken/hardcoded)                        │ (aggregator/quality)                      │
│         ▼                                           ▼                                           │
│   ┌─────────────┐                             ┌─────────────┐                                   │
│   │  DISABLED   │ ──▶ Skipped                 │  EXCLUDED   │ ──▶ Data ignored                 │
│   └─────────────┘                             └─────────────┘                                   │
│         │                                                                                        │
│         │ (end of life)                                                                         │
│         ▼                                                                                        │
│   ┌─────────────┐                                                                               │
│   │ DEPRECATED  │ ──▶ Pending removal                                                           │
│   └─────────────┘                                                                               │
│                                                                                                  │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                                  │
│   EXAMPLES:                                                                                      │
│   ─────────                                                                                      │
│   aws           │ ENABLED  + INCLUDED  │ Primary data source                                    │
│   primeintellect│ ENABLED  + EXCLUDED  │ Aggregator (avoid double-counting)                     │
│   paperspace    │ DISABLED + EXCLUDED  │ Acquired by DigitalOcean                               │
│   ibm_cloud     │ DISABLED + EXCLUDED  │ 100% hardcoded fallback                                │
│                                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## Failure Detection State Machine

```
                    ┌─────────────────────────────────────────────────────────────────────┐
                    │                  COLLECTION RESULT RECEIVED                          │
                    │                  (empty or error from collector)                     │
                    └──────────────────────────────┬──────────────────────────────────────┘
                                                   │
                                                   ▼
                    ┌─────────────────────────────────────────────────────────────────────┐
                    │                    LOAD HISTORICAL DATA                              │
                    │                    (last 30 days)                                    │
                    │                                                                      │
                    │   • instance_count       • days_with_data                           │
                    │   • first_seen           • last_seen                                │
                    │   • total_records                                                   │
                    └──────────────────────────────┬──────────────────────────────────────┘
                                                   │
                                                   ▼
                    ┌─────────────────────────────────────────────────────────────────────┐
                    │                   EVALUATE FAILURE CONDITIONS                        │
                    └──────────────────────────────┬──────────────────────────────────────┘
                                                   │
            ┌──────────────────────────────────────┼──────────────────────────────────────┐
            │                                      │                                      │
   [New provider?]                    [No data in 7+ days?]               [Historical exists?]
   [No history]                       [Already stale]                     [Now empty]
            │                                      │                                      │
            ▼                                      ▼                                      ▼
    ┌───────────────┐                    ┌───────────────┐                    ┌───────────────┐
    │ NOT FAILURE   │                    │ NOT FAILURE   │                    │   CHECK       │
    │               │                    │               │                    │   SEVERITY    │
    │ Expected for  │                    │ Provider may  │                    │               │
    │ new providers │                    │ be deprecated │                    │ Historical    │
    │               │                    │               │                    │ >5 days data? │
    └───────────────┘                    └───────────────┘                    └───────┬───────┘
                                                                                      │
                                                                          ┌───────────┴───────────┐
                                                                          │                       │
                                                                       [YES]                   [NO]
                                                                          │                       │
                                                                          ▼                       ▼
                                                              ┌───────────────────┐   ┌───────────────────┐
                                                              │  IS FAILURE       │   │  NOT FAILURE      │
                                                              │                   │   │                   │
                                                              │  Email alert      │   │  Intermittent     │
                                                              │  status='failed'  │   │  provider         │
                                                              │                   │   │  status='no_data' │
                                                              └───────────────────┘   └───────────────────┘
```

---

## Daily Timeline

```
         3:00 AM                    5:59 AM        6:00 AM                    7:00 AM (Mon)         8:00 AM
            │                          │              │                            │                   │
            ▼                          ▼              ▼                            ▼                   ▼
    ┌───────────────┐          ┌───────────────┐  ┌───────────────────────────────────────────────────────┐
    │ WAL CHECKPOINT│          │ SERVICE       │  │                     COLLECTION                        │
    │ + BACKUP      │          │ RESTART       │  │                                                       │
    │ ROTATION      │          │               │  │  ┌─────────────────────────────────────────────────┐ │
    │               │          │ Clear caches  │  │  │ Phase 1: true_api    (0s)   - 4 workers        │ │
    └───────────────┘          │ Fresh start   │  │  │ Phase 2: fast_web    (30s)  - 6 workers        │ │
                               └───────────────┘  │  │ Phase 3: medium_web  (90s)  - 4 workers        │ │
                                                  │  │ Phase 4: careful_web (150s) - 3 workers        │ │
                                                  │  └─────────────────────────────────────────────────┘ │
                                                  │                           │                          │
                                                  │                           ▼                          │
                                                  │  ┌─────────────────────────────────────────────────┐ │
                                                  │  │                    VALIDATION                   │ │
                                                  │  └─────────────────────────────────────────────────┘ │
                                                  │                           │                          │
                                                  │                           ▼                          │
                                                  │  ┌─────────────────────────────────────────────────┐ │
                                                  │  │                    ANALYSIS                     │ │
                                                  │  │              (alerts, new instances)            │ │
                                                  │  └─────────────────────────────────────────────────┘ │
                                                  │                           │                          │
                                                  │                           ▼                          │
                                                  │  ┌─────────────────────────────────────────────────┐ │
                                                  │  │                  HEALTH CHECK                   │ │
                                                  │  │               (Claude Code report)              │ │
                                                  │  └─────────────────────────────────────────────────┘ │
                                                  └───────────────────────────────────────────────────────┘
                                                                                                      │
                                                                              ┌───────────────────────┘
                                                                              │
                                                  ┌───────────────────────────┴───────────────────────────┐
                                                  │                    WEEKLY VALIDATION                   │
                                                  │                    (Mondays 7:00 AM)                   │
                                                  │                                                        │
                                                  │  Claude Code validates collectors against live sites   │
                                                  │  Detects pricing model mismatches, missing tiers       │
                                                  │  Generates validation report (no code edits)           │
                                                  └────────────────────────────────────────────────────────┘
                                                                                                      │
                                                                                                      │
                                                  ┌───────────────────────────────────────────────────┴───┐
                                                  │                      REPORTING                         │
                                                  │                    (8:00 AM daily)                     │
                                                  │                                                        │
                                                  │  1. Comprehensive Daily Report                         │
                                                  │  2. AWS Spot History Report                            │
                                                  │  3. GPU Market MoM Report                              │
                                                  │                                                        │
                                                  │  → admin@example.com                                │
                                                  └────────────────────────────────────────────────────────┘
```

---

## Service Lifecycle States

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                              SERVICE LIFECYCLE (systemd)                                         │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                                  │
│                                       ┌───────────────┐                                         │
│                                       │    STOPPED    │                                         │
│                                       │               │                                         │
│                                       │ service_status│                                         │
│                                       │   = 'stopped' │                                         │
│                                       └───────┬───────┘                                         │
│                                               │                                                  │
│                                   [systemctl start]                                             │
│                                               │                                                  │
│                                               ▼                                                  │
│                                       ┌───────────────┐                                         │
│                                       │   STARTING    │                                         │
│                                       │               │                                         │
│                                       │ Initialize DB │                                         │
│                                       │ Load config   │                                         │
│                                       │ Check today's │                                         │
│                                       │ collection    │                                         │
│                                       └───────┬───────┘                                         │
│                                               │                                                  │
│                              ┌────────────────┴────────────────┐                                │
│                              │                                 │                                 │
│               [Not collected + >5 min to schedule]    [Otherwise]                               │
│                              │                                 │                                 │
│                              ▼                                 ▼                                 │
│                    ┌───────────────────┐            ┌───────────────────┐                       │
│                    │ INITIAL COLLECTION│            │   WAITING/IDLE    │                       │
│                    │                   │            │                   │                       │
│                    │ Run collection    │            │ Sleep 60s loops   │                       │
│                    │ immediately       │            │ Check time        │                       │
│                    └─────────┬─────────┘            │ Check shutdown    │                       │
│                              │                      │                   │                       │
│                              │                      │ service_status    │                       │
│                              │                      │   = 'running'     │                       │
│                              │                      └─────────┬─────────┘                       │
│                              │                                │                                  │
│                              │              [time >= collection_time]                           │
│                              │                                │                                  │
│                              └────────────────┬───────────────┘                                 │
│                                               │                                                  │
│                                               ▼                                                  │
│                                       ┌───────────────┐                                         │
│                                       │  COLLECTING   │                                         │
│                                       │               │                                         │
│                                       │ Parallel      │                                         │
│                                       │ collection    │                                         │
│                                       │ phases 1-4    │                                         │
│                                       └───────┬───────┘                                         │
│                                               │                                                  │
│                              ┌────────────────┴────────────────┐                                │
│                              │                                 │                                 │
│                          [Success]                         [Exception]                          │
│                              │                                 │                                 │
│                              ▼                                 ▼                                 │
│                    ┌───────────────────┐            ┌───────────────────┐                       │
│                    │ ANALYSIS/HEALTH   │            │      ERROR        │                       │
│                    │                   │            │                   │                       │
│                    │ Run alerts        │            │ service_status    │                       │
│                    │ Run health check  │            │   = 'error'       │                       │
│                    │ Update metadata   │            │ Log stack trace   │                       │
│                    └─────────┬─────────┘            │ Re-raise          │                       │
│                              │                      └─────────┬─────────┘                       │
│                              │                                │                                  │
│                              │                    [systemd restart policy]                      │
│                              │                                │                                  │
│                              ▼                                │                                  │
│                    ┌───────────────────┐                      │                                  │
│                    │  BACK TO IDLE     │◀─────────────────────┘                                 │
│                    │                   │                                                         │
│                    │ Schedule next     │                                                         │
│                    │ collection        │                                                         │
│                    │ (tomorrow 6 AM)   │                                                         │
│                    └───────────────────┘                                                         │
│                                                                                                  │
│  ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─  │
│                                                                                                  │
│                              [shutdown signal / systemctl stop]                                 │
│                                               │                                                  │
│                                               ▼                                                  │
│                                       ┌───────────────┐                                         │
│                                       │   SHUTDOWN    │                                         │
│                                       │               │                                         │
│                                       │ Graceful exit │                                         │
│                                       │ Update status │                                         │
│                                       └───────────────┘                                         │
│                                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## Database Record State Transitions

```
┌───────────────────────────────────────────────────────────────────────────────────────┐
│                          DATABASE RECORD LIFECYCLE                                     │
├───────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                        │
│   COLLECTOR OUTPUT                                                                     │
│         │                                                                              │
│         ▼                                                                              │
│   ┌─────────────────┐                                                                 │
│   │  RAW RECORD     │                                                                 │
│   │                 │                                                                 │
│   │  {provider,     │                                                                 │
│   │   instance,     │                                                                 │
│   │   price,        │                                                                 │
│   │   gpu_type...}  │                                                                 │
│   └────────┬────────┘                                                                 │
│            │                                                                           │
│            ▼                                                                           │
│   ┌─────────────────┐     ┌─────────────────┐                                         │
│   │  STANDARDIZE    │────▶│  VALIDATE       │                                         │
│   │                 │     │                 │                                         │
│   │  • GPU type     │     │  • Price bounds │                                         │
│   │    normalize    │     │  • Statistical  │                                         │
│   │  • Currency     │     │    outliers     │                                         │
│   │    convert      │     │  • Tier rules   │                                         │
│   │  • Pricing      │     │                 │                                         │
│   │    model map    │     │                 │                                         │
│   └─────────────────┘     └────────┬────────┘                                         │
│                                    │                                                   │
│                      ┌─────────────┴─────────────┐                                    │
│                      │                           │                                     │
│                  [VALID]                    [INVALID]                                 │
│                      │                           │                                     │
│                      ▼                           ▼                                     │
│           ┌─────────────────┐         ┌─────────────────┐                             │
│           │ CHECK DUPLICATE │         │   REJECTED      │                             │
│           │                 │         │                 │                             │
│           │ Same (provider, │         │ Logged as       │                             │
│           │  instance,      │         │ validation      │                             │
│           │  region,        │         │ failure         │                             │
│           │  pricing_model, │         │                 │                             │
│           │  snapshot_date) │         │ NOT inserted    │                             │
│           └────────┬────────┘         └─────────────────┘                             │
│                    │                                                                   │
│       ┌────────────┴────────────┐                                                     │
│       │                         │                                                      │
│   [EXISTS]                  [NEW]                                                     │
│       │                         │                                                      │
│       ▼                         ▼                                                      │
│   ┌─────────────────┐   ┌─────────────────┐                                           │
│   │   UPDATE        │   │    INSERT       │                                           │
│   │                 │   │                 │                                           │
│   │ REPLACE with    │   │ New record      │                                           │
│   │ new price/data  │   │ in pricing_     │                                           │
│   │                 │   │ history         │                                           │
│   └────────┬────────┘   └────────┬────────┘                                           │
│            │                     │                                                     │
│            └──────────┬──────────┘                                                    │
│                       │                                                                │
│                       ▼                                                                │
│           ┌─────────────────────┐                                                     │
│           │   PERSISTED         │                                                     │
│           │                     │                                                     │
│           │ In pricing_history  │                                                     │
│           │ Available via       │                                                     │
│           │ normalized_pricing  │                                                     │
│           │ view                │                                                     │
│           └─────────────────────┘                                                     │
│                                                                                        │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

---

## Legend

| Symbol | Meaning |
|--------|---------|
| `───▶` | State transition |
| `[condition]` | Guard condition for transition |
| `┌─────┐` | State or decision node |
| `•` | Action within state |
| `▼` | Flow direction |

---

## Key State Properties

| State | Entry Action | Exit Action | Duration |
|-------|--------------|-------------|----------|
| IDLE | Update last_collection_end | Set last_collection_start | ~22 hours |
| COLLECTION | Log start, init FailureDetector | Log summary stats | ~14 minutes |
| VALIDATION | None | Count accepted/rejected | Per-record |
| ANALYSIS | Query for new instances | Send alert emails | ~1-2 minutes |
| HEALTH_CHECK | Analyze logs | Send HTML report | ~30 minutes max |
| REPORTING | None | Log completion | ~2-3 minutes |

---

*Generated: 2026-01-10*
*System: GPU Price Tracker v2.0*
*Database: 694K records, 36 active providers*
