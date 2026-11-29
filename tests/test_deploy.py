"""The VPS kit must stay consistent with the PC scheduler and never expose the Gateway."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ps1_times():
    out = set()
    for line in (ROOT / "tools/sched/register.ps1").read_text(encoding="utf-8").splitlines():
        m = re.match(r'^Add-Job "[^"]+"\s+"(\w+)"\s+@\(([^)]*)\)(?:\s+"([^"]*)")?\s*$', line.strip())
        if m:
            for hh, mm in re.findall(r'"(\d\d):(\d\d)"', m.group(2)):
                out.add((int(hh), int(mm), f"{m.group(1)} {m.group(3) or ''}".strip()))
    return out


def _cron_times():
    out = set()
    for line in (ROOT / "deploy/crontab").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(\d+) (\d+) \* \* 1-5 cd /opt/tempo && \.venv/bin/python -m tempo\.sched (.+)$", line)
        if m:
            out.add((int(m.group(2)), int(m.group(1)), m.group(3).strip()))
    return out


def test_vps_crontab_runs_the_same_jobs_at_the_same_times_as_the_pc():
    assert _cron_times() and _cron_times() == _ps1_times()


def test_every_cron_line_is_a_full_command_not_a_variable():
    lines = [ln for ln in (ROOT / "deploy/crontab").read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
    assert all(re.match(r"^(\d+ \d+ \* \* (1-5|\*)|\*/10 \* \* \* \*) cd /opt/tempo && ", ln) for ln in lines), lines


def test_the_watchdog_runs_every_ten_minutes_all_week():
    text = (ROOT / "deploy/crontab").read_text(encoding="utf-8")
    assert "*/10 * * * * cd /opt/tempo && .venv/bin/python -m tempo.watchdog >> logs/watchdog.log 2>&1" in text


def test_gateway_image_is_pinned_and_ports_are_localhost_only():
    compose = (ROOT / "deploy/docker-compose.yml").read_text(encoding="utf-8")
    image = re.search(r"image:\s*(\S+)", compose).group(1)
    assert re.search(r":\d+\.\d+\.\d+\w*$", image), image          # an exact version, never latest/stable
    ports = re.findall(r'-\s*"([^"]+)"', compose)
    assert ports and all(p.startswith("127.0.0.1:") for p in ports)
    assert "TRADING_MODE: paper" in compose


def test_gateway_credentials_file_is_never_committed():
    assert "deploy/gateway.env" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_files_run_on_linux_have_unix_line_endings():
    for name in ("deploy/bootstrap.sh", "deploy/crontab"):
        assert b"\r\n" not in (ROOT / name).read_bytes(), name


def test_gateway_gets_a_full_login_every_night_after_the_ibkr_reset_and_the_watchdog_maintenance_window():
    """IBC's 23:59 autorestart resumes a stored session token; the second resume in a row after one full login is refused
    ('Unrecognized Username or Password', seen 2026-11-13 and 2026-11-14). A daily container restart does a full login
    (about 5 s, no 2FA on paper) so the token chain never gets that long."""
    from tempo.watchdog import MAINTENANCE_END
    lines = [ln for ln in (ROOT / "deploy/crontab").read_text(encoding="utf-8").splitlines() if "docker compose" in ln and "restart" in ln]
    assert len(lines) == 1, lines
    m = re.match(r"^(\d+) (\d+) \* \* \* cd /opt/tempo && sudo -n docker compose -f deploy/docker-compose\.yml restart >> logs/gateway_restart\.log 2>&1$", lines[0])
    assert m, lines[0]
    minute, hour = int(m.group(1)), int(m.group(2))
    assert (hour, minute) > (MAINTENANCE_END.hour, MAINTENANCE_END.minute + 20)   # IBKR's reset ends about 00:45 ET
    assert hour < 3                                                               # still a night, far from the 06:30 morning job


def test_exits_can_run_on_every_early_close_day():
    """The market closes at 13:00 on those days, so the 15:46-15:55 runs find it shut (8 exits missed on 2026-11-27)."""
    from datetime import datetime

    from tempo.hours import EARLY_CLOSE_DAYS, EASTERN
    from tempo.paper_run import exits_allowed
    exits = [(h, m, job) for h, m, job in _cron_times() if job.startswith("exits")]
    assert EARLY_CLOSE_DAYS
    for day in EARLY_CLOSE_DAYS:
        open_runs = [job for h, m, job in exits if exits_allowed(datetime(day.year, day.month, day.day, h, m, tzinfo=EASTERN))]
        assert len(open_runs) >= 2 and "exits --final" in open_runs, (day, open_runs)


def test_x4_trades_every_day_before_the_daily_report_reads_it():
    lines = (ROOT / "deploy/crontab").read_text(encoding="utf-8").splitlines()
    assert "20 20 * * * cd /opt/tempo && .venv/bin/python -m tempo.x4_trade >> logs/x4.log 2>&1" in lines
    runs = [ln.split()[:2] for ln in lines if "tempo.x4_trade" in ln and not ln.startswith("#")]
    assert runs == [["20", "20"], ["20", "22"], ["20", "3"], ["20", "8"]]  # later tries: Yahoo's close can be hours late
    assert any(ln.startswith("30 21 * * * ") and "tempo.daily_report" in ln for ln in lines)


def test_reconcile_runs_every_day_between_x4_and_the_daily_report():
    lines = (ROOT / "deploy/crontab").read_text(encoding="utf-8").splitlines()
    assert "45 20 * * * cd /opt/tempo && .venv/bin/python -m tempo.reconcile >> logs/reconcile.log 2>&1" in lines
