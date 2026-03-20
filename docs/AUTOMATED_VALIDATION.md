# Automated Weekly Collector Validation

**Purpose**: Automated validation of web scraping collectors against live website data to detect pricing model label drift.

**Status**: ✅ ACTIVE - Runs every Monday at 7:00 AM

---

## Overview

The price tracker monitors 35 cloud GPU providers, with 28 using web scraping to extract pricing data. Provider websites change their pricing structures over time (new models, renamed tiers, different billing units), which can cause collectors to mislabel data.

**Example Issue (October 2025)**:
- **Verda** changed pricing structure: `6_month` → `dynamic`, `2_year` → `spot`
- Collector continued using old labels, accumulating 2,094 incorrectly labeled records
- Manual validation caught and fixed the issue

This automated system prevents such drift by validating collectors weekly against current website data.

---

## System Architecture

### Components

**1. Validation Script** (`scripts/weekly_collector_validation.sh`)
- Bash script that orchestrates the validation process
- Uses Claude Code in headless mode with parallel sub-agents
- Runs with 1-hour timeout to handle long-running validations
- Generates email reports with findings

**2. SystemD Service** (`/etc/systemd/system/collector-validation.service`)
```ini
[Unit]
Description=Weekly Web Scraping Collector Validation
After=network-online.target

[Service]
Type=oneshot
User=ig88
WorkingDirectory=/opt/gpu-pricing-tracker
Environment="PATH=/opt/gpu-pricing-tracker/venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/opt/gpu-pricing-tracker/scripts/weekly_collector_validation.sh
TimeoutStartSec=3600
```

**3. SystemD Timer** (`/etc/systemd/system/collector-validation.timer`)
```ini
[Timer]
OnCalendar=Mon *-*-* 07:00:00
Persistent=true
AccuracySec=1h
```

**4. Output Logs**
- **Service log**: `logs/weekly_collector_validation.log`
- **SystemD journal**: `journalctl -u collector-validation.service`

---

## How It Works

### Validation Process

```mermaid
graph TD
    A[Monday 7:00 AM] --> B[SystemD Timer Triggers]
    B --> C[Run Validation Script]
    C --> D[Identify Web Scraping Collectors]
    D --> E[Query DB for Multi-Model Collectors]
    E --> F[Launch Parallel Claude Code Agents]
    F --> G[Each Agent: Read Collector Code]
    G --> H[Each Agent: Fetch Live Website Data]
    H --> I[Each Agent: Compare Labels vs Reality]
    I --> J[Compile Validation Report]
    J --> K[Email to admin@example.com]
    K --> L[Log Results]
```

### Agent Validation Steps

Each parallel agent validates one collector:

1. **Read Collector Code**
   - Identify URLs being scraped
   - Extract pricing model labels assigned in code
   - Note which table columns map to which labels

2. **Fetch Live Website Data**
   - Use `WebFetch` to retrieve current HTML
   - Extract actual pricing model names from tables/sections
   - Capture current terminology used on website

3. **Compare & Detect Mismatches**
   - Match collector labels against website terminology
   - Detect: wrong labels, missing pricing tiers, billing unit changes
   - Flag discrepancies like "collector uses `reserved_1yr` but website shows `36-month contract`"

4. **Report Findings**
   - "NO DISCREPANCIES FOUND" if all labels match
   - Detailed mismatch report with recommended fixes if issues found

### Claude Code Headless Configuration

```bash
claude --print \
  --output-format json \
  --allowedTools "Task,WebFetch,Read,Grep,Glob,Bash(python3:*)" \
  --append-system-prompt "DO NOT edit any code files. Your role is to validate and report only."
```

**Key Permissions**:
- `Task`: Launch parallel sub-agents for each collector
- `WebFetch`: Retrieve live website data
- `Read`: Read collector Python files
- `Grep/Glob`: Find web scraping collectors
- `Bash(python3:*)`: Query database for multi-model collectors

---

## Email Report Format

### All Clear Example

```
=== WEB SCRAPING COLLECTOR VALIDATION REPORT ===
Date: October 21, 2025
Collectors Validated: 28

✅ COLLECTORS WITH NO ISSUES (28):
- Crusoe, DigitalOcean, Hotaisle, Hyperbolic, Modal, Oblivus,
  PrimeIntellect, Cirrascale, Verda, Paperspace, VastAI,
  Vultr, Baseten, [...]

⚠️ COLLECTORS REQUIRING ATTENTION (0):
None

=== END REPORT ===
```

### Issues Found Example

```
=== WEB SCRAPING COLLECTOR VALIDATION REPORT ===
Date: October 21, 2025
Collectors Validated: 28

✅ COLLECTORS WITH NO ISSUES (26):
- Crusoe, DigitalOcean, Hotaisle, [...]

⚠️ COLLECTORS REQUIRING ATTENTION (2):

**SomeProvider**
- Issue: Pricing model label mismatch
- Collector Labels: reserved_1yr, spot
- Website Labels: 36-month contract, preemptible
- Recommended Fix: Change reserved_1yr → reserved_3yr in schema

**AnotherProvider**
- Issue: Missing pricing model detection
- Website Shows: "dynamic pricing" option
- Collector Missing: No detection pattern for dynamic pricing
- Recommended Fix: Add dynamic pricing pattern to schema

=== END REPORT ===
```

---

## What Gets Validated

### Pricing Model Labels
- `on_demand` vs `on-demand` vs `pay-as-you-go`
- `spot` vs `interruptible` vs `preemptible`
- `reserved` vs `committed` vs `contract`
- `dynamic` vs `flexible` vs `variable`

### Contract Durations
- `reserved_1yr` vs `reserved_3yr` vs `36-month contract`
- Mismatch example: Collector says "1yr" but website shows "36 months"

### Billing Units
- Per-second vs per-minute vs per-hour
- Per-GPU vs total instance pricing
- Mismatch example: Collector expects "per_second" but website bills "per minute"

### Missing Pricing Tiers
- Website adds new pricing model (e.g., "serverless")
- Collector doesn't have detection pattern
- Results in lost data collection opportunities

---

## Management Commands

### Check Status

```bash
# View timer status
sudo systemctl status collector-validation.timer

# List all timers (find next run time)
sudo systemctl list-timers --all | grep collector-validation

# Check service status
sudo systemctl status collector-validation.service
```

### Manual Execution

```bash
# Run validation now (useful for testing)
sudo systemctl start collector-validation.service

# Watch real-time logs
sudo journalctl -u collector-validation.service -f

# View validation script log
tail -f /opt/gpu-pricing-tracker/logs/weekly_collector_validation.log
```

### Enable/Disable

```bash
# Disable weekly validation
sudo systemctl stop collector-validation.timer
sudo systemctl disable collector-validation.timer

# Re-enable
sudo systemctl enable collector-validation.timer
sudo systemctl start collector-validation.timer
```

### Modify Schedule

Edit timer file:
```bash
sudo nano /etc/systemd/system/collector-validation.timer

# Change this line:
OnCalendar=Mon *-*-* 07:00:00

# Examples:
# Every day at 3 AM: OnCalendar=*-*-* 03:00:00
# Every Sunday at 6 AM: OnCalendar=Sun *-*-* 06:00:00
# Twice weekly (Mon/Thu): OnCalendar=Mon,Thu *-*-* 07:00:00

# Reload and restart
sudo systemctl daemon-reload
sudo systemctl restart collector-validation.timer
```

---

## Troubleshooting

### Validation Fails to Run

**Check timer is active**:
```bash
sudo systemctl list-timers | grep collector-validation
# Should show: "Mon 2025-10-XX 07:00:00 ..."
```

**If timer is inactive**:
```bash
sudo systemctl enable collector-validation.timer
sudo systemctl start collector-validation.timer
```

### Email Not Received

**Check email configuration**:
```bash
# Email sends via Python using .env settings
python3 -c "# from .env: GMAIL_USER, GMAIL_APP_PASSWORD; print('OK')"
```

**Check log for email send errors**:
```bash
grep "Failed to send email" logs/weekly_collector_validation.log
```

### Validation Times Out

**Current timeout**: 1 hour (3600 seconds)

**Increase if needed**:
```bash
sudo nano /etc/systemd/system/collector-validation.service

# Change:
TimeoutStartSec=3600
# To:
TimeoutStartSec=7200  # 2 hours

sudo systemctl daemon-reload
sudo systemctl restart collector-validation.service
```

### Claude Code Not Found

**Verify Claude Code installation**:
```bash
which claude
# Should output: /usr/local/bin/claude or similar
```

**Check PATH in service**:
```bash
sudo nano /etc/systemd/system/collector-validation.service

# Ensure PATH includes Claude Code location:
Environment="PATH=/opt/gpu-pricing-tracker/venv/bin:/usr/local/bin:/usr/bin:/bin"
```

---

## Performance & Resource Usage

### Expected Performance
- **Runtime**: 5-15 minutes (depends on number of collectors with issues)
- **Memory**: ~200-300MB peak (Claude Code + parallel agents)
- **CPU**: Moderate (multiple Python processes + web requests)
- **Network**: ~50-100 HTTP requests (WebFetch for each collector)

### Optimization Notes
- Validation runs at 7:00 AM Monday (low system load time)
- After daily collection (6:00 AM) and before daily report (8:00 AM)
- Parallel agents maximize throughput
- Results cached in JSON for email generation

---

## Maintenance History

### October 2025 - Initial Implementation
- Created validation system after Verda pricing model drift
- Fixed 5 collectors with pricing model mismatches
- Validated all 28 web scraping collectors
- Configured Monday 7 AM schedule

### Future Enhancements (Potential)
- [ ] Store validation results in SQLite for trend analysis
- [ ] Dashboard showing collector health over time
- [ ] Slack notifications in addition to email
- [ ] Automated PRs for simple fixes (e.g., label renames)
- [ ] Quarterly full validation of API-based collectors
- [ ] Integration with health check system for unified reporting

---

## Related Documentation

- **CLAUDE.md**: Main documentation with validation commands
- **COLLECTOR_REFACTORING_GUIDE.md**: How collectors are structured
- **DISASTER_RECOVERY.md**: Backup and recovery procedures
- **CLAUDE_HISTORY.md**: Historical context on collector fixes

---

## Support & Contact

**Issues**: Email findings to admin@example.com
**Logs**: `/opt/gpu-pricing-tracker/logs/weekly_collector_validation.log`
**Service**: `sudo journalctl -u collector-validation.service -f`
**Manual Run**: `sudo systemctl start collector-validation.service`

---

*Automated validation powered by Claude Code in headless mode*
*Last Updated: October 13, 2025*
