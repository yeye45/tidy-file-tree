"""Stats-only execution state persistence for actual apply batches.

Stores only numeric counters, status enums, root object identity, and
timestamps in `<state_dir>/apply-state.json`. Never stores file paths,
action reasons, or error text so protected/SECRET paths cannot leak.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from safety import assert_no_links

APPLY_STATE_FILE = 'apply-state.json'
APPLY_STATE_FORMAT = 'tidy-file-tree-apply-state-v1'
APPLY_STATE_VERSION = 1
LOCK_FILE = 'executor.lock'
STALE_RUNNING_SECONDS = 300

VALID_STATUSES = frozenset({
    'running', 'completed', 'partial', 'stopped', 'eof',
    'interrupted', 'no_changes', 'blocked',
})
INCOMPLETE_STATUSES = frozenset({'partial', 'stopped', 'eof', 'interrupted'})
VALID_STOP_REASONS = frozenset({None, 'user_stop', 'eof', 'interrupted', 'blocked'})
VALID_SOURCES = frozenset({'actions', 'plan', 'rename'})


def state_path(state_dir):
    return Path(state_dir) / APPLY_STATE_FILE


def owns_apply_state(path):
    """Return True only when an existing file is a state file written by this module."""
    try:
        assert_no_links(path)
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        return isinstance(data, dict) and data.get('format') == APPLY_STATE_FORMAT
    except (OSError, ValueError):
        return False


def build_record(*, root_id, run_id, source_kind, tracked_plan, status,
                 planned, completed, blocked, batch_size,
                 stop_reason=None, started_at=None, updated_at=None, finished_at=None,
                 journal_seq_before=0, journal_seq_last=0):
    if status not in VALID_STATUSES:
        raise ValueError(f'invalid apply status: {status}')
    if stop_reason not in VALID_STOP_REASONS:
        raise ValueError(f'invalid stop reason: {stop_reason}')
    planned = max(0, int(planned))
    completed = max(0, min(planned, int(completed)))
    blocked = max(0, int(blocked))
    remaining = planned - completed
    ts = datetime.now(timezone.utc).isoformat()
    return {
        'format': APPLY_STATE_FORMAT,
        'version': APPLY_STATE_VERSION,
        'root_id': {
            'dev': root_id['dev'],
            'ino': root_id['ino'],
            'dir': bool(root_id['dir']),
        },
        'run_id': str(run_id),
        'source_kind': source_kind if source_kind in VALID_SOURCES else 'actions',
        'tracked_plan': bool(tracked_plan),
        'status': status,
        'stop_reason': stop_reason,
        'planned': planned,
        'completed': completed,
        'remaining': remaining,
        'blocked': blocked,
        'batch_size': int(batch_size),
        'pid': os.getpid(),
        'started_at': started_at or ts,
        'updated_at': updated_at or ts,
        'finished_at': finished_at,
        'journal_seq_before': max(0, int(journal_seq_before)),
        'journal_seq_last': max(0, int(journal_seq_last)),
    }


def write_state(state_dir, record, write_artifact_fn):
    path = state_path(state_dir)
    data = (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    write_artifact_fn(path, data, owns_existing=owns_apply_state)
    return path


def is_executor_locked(state_dir):
    """Non-blocking, read-only probe of executor.lock.

    Returns True if locked by an active process, False if unlocked or absent,
    and None if the lock state could not be determined.
    """
    lock = Path(state_dir) / LOCK_FILE
    try:
        assert_no_links(lock)
        if not lock.is_file():
            return False
        with open(lock, 'r+b') as handle:
            handle.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            try:
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_UN)
            except OSError:
                pass
            return False
    except OSError:
        return None


def _parse_iso(ts):
    if not isinstance(ts, str) or not ts:
        return None
    try:
        parsed = datetime.fromisoformat(ts.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def _is_int(value):
    return type(value) is int and value >= 0


def _row_meta(row):
    try:
        value = json.loads(row.get('reason', ''))
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def read_and_evaluate(state_dir, root_id, journal_rows, done_rows, active_seqs, *, now_utc=None):
    """Read apply-state.json and reconcile it with executor lock and journal history."""
    path = state_path(state_dir)
    try:
        assert_no_links(path)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None

    if not isinstance(data, dict) or data.get('format') != APPLY_STATE_FORMAT:
        return None
    if data.get('version') != APPLY_STATE_VERSION:
        return None
    if data.get('root_id') != root_id:
        return None

    run_id = data.get('run_id')
    status = data.get('status')
    stop_reason = data.get('stop_reason')
    source_kind = data.get('source_kind')
    tracked_plan = data.get('tracked_plan')
    planned = data.get('planned')
    completed_count = data.get('completed')
    remaining = data.get('remaining')
    blocked = data.get('blocked')
    seq_before = data.get('journal_seq_before', 0)
    seq_last = data.get('journal_seq_last', 0)

    if (not isinstance(run_id, str) or not run_id
            or not isinstance(status, str) or status not in VALID_STATUSES
            or (stop_reason is not None and not isinstance(stop_reason, str))
            or stop_reason not in VALID_STOP_REASONS
            or not isinstance(source_kind, str) or source_kind not in VALID_SOURCES
            or not isinstance(tracked_plan, bool)
            or not all(_is_int(v) for v in (planned, completed_count, remaining, blocked, seq_before, seq_last))
            or completed_count > planned
            or remaining != planned - completed_count):
        return None

    seq_watermark = max(seq_before, seq_last)
    newer_forward = [
        row for row in done_rows
        if row['run_id'] != run_id
        and not row['op'].startswith('undo-')
        and row['seq'] > seq_watermark
    ]
    if newer_forward:
        return None

    run_done_rows = [row for row in done_rows if row['run_id'] == run_id]
    run_all_rows = [row for row in journal_rows if row['run_id'] == run_id]
    run_active_rows = [row for row in run_done_rows if row['seq'] in active_seqs]

    if completed_count > 0 and not run_done_rows:
        # Stale/orphaned state if journal has no record of this run.
        return None
    if run_done_rows and not run_active_rows:
        # Every completed operation from this batch has been undone.
        return None

    effective_status = status
    effective_stop_reason = stop_reason
    stale_running = False
    if status == 'running':
        lock_held = is_executor_locked(state_dir)
        if lock_held is False:
            effective_status = 'interrupted'
            effective_stop_reason = 'interrupted'
            stale_running = True
        elif lock_held is None:
            updated = _parse_iso(data.get('updated_at'))
            current = now_utc or datetime.now(timezone.utc)
            if updated is None or (current - updated).total_seconds() > STALE_RUNNING_SECONDS:
                effective_status = 'interrupted'
                effective_stop_reason = 'interrupted'
                stale_running = True

    recovered = any(
        _row_meta(row).get('recorded_by') == 'recover' or row.get('status') == 'aborted'
        for row in run_all_rows
    )

    return {
        'runId': run_id,
        'sourceKind': source_kind,
        'trackedPlan': tracked_plan,
        'status': effective_status,
        'stopReason': effective_stop_reason,
        'planned': planned,
        'completed': completed_count,
        'remaining': remaining,
        'blocked': blocked,
        'staleRunning': stale_running,
        'recovered': recovered,
        'startedAt': data.get('started_at') if isinstance(data.get('started_at'), str) else None,
        'updatedAt': data.get('updated_at') if isinstance(data.get('updated_at'), str) else None,
        'finishedAt': data.get('finished_at') if isinstance(data.get('finished_at'), str) else None,
    }
