"""Telegram progress from structured events. Never render arguments or model text."""
import inspect
import re
import threading
import time

_MEDIA_LINE_RE = re.compile(r'(?m)^\s*MEDIA:\S+\s*$')

_LABELS = {
    'read': '파일 읽기', 'view_file': '파일 읽기', 'read_file': '파일 읽기',
    'view_file_outline': '파일 구조 확인', 'view_code_item': '코드 확인',
    'write': '파일 저장', 'write_file': '파일 저장',
    'edit': '파일 수정', 'edit_file': '파일 수정', 'file_change': '파일 수정',
    'apply_patch': '패치 적용', 'replace_file_content': '파일 수정', 'multi_replace_file_content': '파일 수정',
    'grep': '내용 검색', 'grep_search': '내용 검색',
    'glob': '파일 검색', 'find_by_name': '파일 검색', 'list_dir': '폴더 확인',
    'web_search': '웹 검색', 'websearch': '웹 검색', 'search_web': '웹 검색',
    'webfetch': '웹페이지 읽기', 'read_url_content': '웹페이지 읽기', 'browser_subagent': '브라우저 작업',
    'agent': '하위 작업 위임', 'task': '하위 작업 위임', 'invoke_subagent': '하위 작업 위임',
    'define_subagent': '하위 에이전트 정의', 'manage_subagents': '하위 에이전트 관리',
    'collab_tool_call': '에이전트 협업', 'mcp_tool_call': '외부 도구 호출',
    'image_view': '이미지 확인', 'view_image': '이미지 확인',
    'bash': '터미널 실행', 'command_execution': '터미널 실행', 'run_command': '터미널 실행',
    'exec_command': '터미널 실행', 'tool_call': '도구 호출', 'tool_use': '도구 호출',
    'todowrite': '계획 정리', 'update_steps': '진행 단계 갱신',
    'write_stdin': '실행 결과 확인', 'manage_task': '백그라운드 작업 확인', 'ask_question': '질문 전달',
}


def label(name, command=''):
    name = str(name).lower()
    if name in ('bash', 'command_execution', 'run_command', 'exec_command'):
        import re
        for pattern, title in (
            (r'pytest|unittest|offline\.sh|npm test', '테스트 실행'),
            (r'git (?:status|diff|log)', 'Git 변경 사항 확인'),
            (r'rg|grep', '내용 검색'), (r'ls|find', '파일 목록 확인'),
            (r'cat|sed|head|tail', '파일 읽기'), (r'python3?', '파이썬 실행'),
        ):
            if re.search(r'\b(?:' + pattern + r')\b', str(command)[:512]):
                return title + ' (터미널)'
    return _LABELS.get(name, '도구 실행')


def elapsed(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return (f'{minutes}분 ' if minutes else '') + f'{seconds}초'


class WorkCard:
    def __init__(self, update, tick_s=3.5, is_flooded=None):
        self.start = time.monotonic()
        self.update = update
        self.tick_s = max(0.5, float(tick_s))
        self.is_flooded = is_flooded
        self.rows = {}
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.worker = None
        self.round = 0
        self.phase = ''
        self._last_sent = ''
        self._fail_streak = 0
        if update:
            self.worker = threading.Thread(target=self._tick, daemon=True)
            self.worker.start()

    def _tick(self):
        wait_s = self.tick_s
        while not self.stop.wait(wait_s):
            if self.stop.is_set():
                break
            if self.is_flooded and self.is_flooded():
                self._fail_streak = min(self._fail_streak + 1, 4)
                wait_s = min(60.0, self.tick_s * (2 ** self._fail_streak))
                continue
            text = self.render()
            if text != self._last_sent:
                try:
                    ok = self.update(text)
                except Exception:
                    ok = False
                if ok is False:
                    self._fail_streak = min(self._fail_streak + 1, 4)
                    wait_s = min(60.0, self.tick_s * (2 ** self._fail_streak))
                else:
                    self._last_sent = text
                    self._fail_streak = 0
                    wait_s = self.tick_s

    def close(self, status):
        self.stop.set()
        if self.worker:
            self.worker.join()
        return self.render(status)

    def record(self, key, title, result=None):
        now = time.monotonic()
        first_tool = False
        with self.lock:
            is_new = key not in self.rows
            if is_new:
                self.rows[key] = (title, None if result else now, None, None)
                first_tool = len(self.rows) == 1
            if result:
                title, start, end, prev = self.rows[key]
                if end is None:
                    self.rows[key] = (title, start, now, result)
        if first_tool and self.update and not self.stop.is_set() and getattr(self, 'on_first_tool', None):
            try:
                self.on_first_tool(self.render())
            except Exception:
                pass

    def event(self, ev):
        kind = ev.get('type')
        item = ev.get('item')
        if isinstance(item, dict) and kind in ('item.started', 'item.updated', 'item.completed'):
            name = item.get('type')
            if name in _LABELS and item.get('id') is not None:
                failed = item.get('status') in ('failed','error') or bool(item.get('exit_code'))
                title = label(item.get('tool') or name, item.get('command'))
                if title == '도구 실행':
                    title = label(name)
                self.record((self.round, 'codex', item['id']), title,
                            ('실패' if failed else '완료') if kind == 'item.completed' else None)
        msg = ev.get('message')
        if isinstance(msg, dict) and isinstance(msg.get('content'), list):
            for part in msg['content']:
                if not isinstance(part, dict):
                    continue
                if part.get('type') == 'tool_use' and part.get('id'):
                    args = part.get('input')
                    command = args.get('command') if isinstance(args, dict) else ''
                    self.record((self.round, 'claude', part['id']), label(part.get('name'), command))
                elif part.get('type') == 'tool_result':
                    key = (self.round, 'claude', part.get('tool_use_id'))
                    if key in self.rows:
                        self.record(key, '', '실패' if part.get('is_error') else '완료')
        step = ev.get('step_update')
        if isinstance(step, dict) and step.get('step_index') is not None:
            name = step.get('tool_name') or step.get('step_type')
            key = (self.round, 'agy', step['step_index'])
            if step.get('tool_name') or name in _LABELS or key in self.rows:
                result = {'DONE':'완료', 'FAILED':'실패', 'ERROR':'실패', 'CANCELLED':'중단'}.get(step.get('state'))
                self.record(key, label(name), result)

    def render(self, status=None):
        now = time.monotonic()
        state = '⏳ 작업 중' if not status else ('✅ 끝' if status == '전송 완료' else '⚠️ ' + status)
        with self.lock:
            rows = list(self.rows.values())
        header = f'{state} · ⏱ {elapsed(now-self.start)} · 도구 {len(rows)}회'
        if self.phase and not status:
            header += ' · ' + self.phase
        lines = []
        size = len(header)
        for title, start, end, result in reversed(rows):
            result = result or ('결과 미확인' if status else '진행 중')
            duration = '' if start is None else f' · {(end or now)-start:.1f}초'
            line = f'· {title} · {result}{duration}'
            size += len(line) + 1
            if size > 3700:
                lines.append(f'… 이전 {len(rows)-len(lines)}건 생략')
                break
            lines.append(line)
        return '\n'.join([header, *reversed(lines)])


class DeferredCard:
    """Delays creating a Telegram work card until delay_s elapses or a tool event arrives."""
    def __init__(self, send_fn, edit_fn, delay_s=1.5, skip_fn=None, late_close_fn=None):
        self.send_fn = send_fn
        self.edit_fn = edit_fn
        self.delay_s = max(0.0, float(delay_s))
        self.skip_fn = skip_fn
        self.late_close_fn = late_close_fn
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.mid = None
        self.closed = False
        self._creating = False
        self._timer = None
        self._final_label = None

    def start(self, initial_label_fn):
        if self.delay_s <= 0:
            if not (self.skip_fn and self.skip_fn()):
                self.ensure(initial_label_fn())
            return
        def _wait():
            if not self.stop.wait(self.delay_s):
                if self.skip_fn and self.skip_fn():
                    return
                self.ensure(initial_label_fn())
        self._timer = threading.Thread(target=_wait, daemon=True)
        self._timer.start()

    def ensure(self, label):
        with self.lock:
            if self.closed or self.mid is not None or self._creating:
                return self.mid
            self._creating = True
        mid = None
        try:
            mid = self.send_fn(label)
        finally:
            late = False
            final_label = None
            with self.lock:
                self._creating = False
                if mid is not None:
                    self.mid = mid
                if self.closed and mid is not None:
                    late = True
                    final_label = self._final_label
            if late and self.late_close_fn:
                try:
                    if final_label is not None and _accepts_two_args(self.late_close_fn):
                        self.late_close_fn(mid, final_label)
                    else:
                        self.late_close_fn(mid)
                except Exception:
                    pass
        return mid

    def update(self, label):
        with self.lock:
            if self.closed:
                return True
            mid = self.mid
            creating = self._creating
        if mid is None:
            if creating:
                return True
            if self.skip_fn and self.skip_fn():
                return True
            return bool(self.ensure(label))
        return bool(self.edit_fn(mid, label))

    def close(self, final_label=None):
        self.stop.set()
        with self.lock:
            self.closed = True
            if final_label is not None:
                self._final_label = final_label
            return self.mid


def _accepts_two_args(fn):
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    pos = 0
    for p in sig.parameters.values():
        if p.kind == inspect.Parameter.VAR_POSITIONAL:
            return True
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
            pos += 1
            if pos >= 2:
                return True
    return False


class DraftStreamer:
    """Throttled, secret/tool-safe progressive text streamer for Telegram."""
    def __init__(self, send_fn, edit_fn, delete_fn, is_unsafe_fn=None, throttle_s=2.4, min_chars=24, async_flush=False):
        self.send_fn = send_fn
        self.edit_fn = edit_fn
        self.delete_fn = delete_fn
        self.is_unsafe_fn = is_unsafe_fn or (lambda _s: False)
        self.throttle_s = max(0.3, float(throttle_s))
        self.min_chars = max(1, int(min_chars))
        self.async_flush = bool(async_flush)
        self.lock = threading.Lock()
        self._flush_cond = threading.Condition(self.lock)
        self._pending_preview = None
        self._flushing = False
        self._timed_out = False
        self._worker = None
        self.buf = []
        self._buf_len = 0
        self.full_override = None
        self.mid = None
        self.closed = False
        self.suppressed = False
        self.last_flush = 0.0
        self.last_sent = ''

    def reset_round(self):
        with self.lock:
            self.buf.clear()
            self._buf_len = 0
            self.full_override = None
            self.suppressed = False
            self._pending_preview = None

    def _current_text_locked(self):
        if self.full_override is not None:
            return self.full_override
        return ''.join(self.buf)

    def _safe_preview(self, raw):
        s = raw.strip()
        if len(s) < self.min_chars:
            return None
        if (s.startswith('{') or s.startswith('```json') or s.startswith('```relay-tool')
                or '"relay_tool"' in s or _MEDIA_LINE_RE.search(s) or '[[audio_as_voice]]' in s
                or '[REMEMBER:' in s or '[TEACH:' in s):
            return None
        if self.is_unsafe_fn(s):
            return None
        if len(s) > 3800:
            s = s[:3800] + '…'
        return s + ' ▍'

    def _flush_loop(self):
        try:
            while True:
                with self._flush_cond:
                    while not self.closed and self._pending_preview is None:
                        if not self._flush_cond.wait(timeout=30.0):
                            if self._pending_preview is None:
                                return
                    if self.closed or self._pending_preview is None:
                        return
                    preview = self._pending_preview
                    self._pending_preview = None
                    mid_to_edit = self.mid
                    self._flushing = True
                try:
                    if mid_to_edit is None:
                        new_mid = self.send_fn(preview)
                        late_del = None
                        with self._flush_cond:
                            if self.closed:
                                late_del = new_mid
                            elif new_mid is not None:
                                self.mid = new_mid
                        if late_del is not None:
                            self.delete_fn(late_del)
                    else:
                        self.edit_fn(mid_to_edit, preview)
                except Exception:
                    pass
                finally:
                    with self._flush_cond:
                        self._flushing = False
                        self._flush_cond.notify_all()
        finally:
            with self._flush_cond:
                if self._worker is threading.current_thread():
                    self._worker = None

    def feed(self, ev):
        if not isinstance(ev, dict):
            return
        delta = None
        override = None
        su = ev.get('step_update')
        if isinstance(su, dict):
            if su.get('step_type') == 'agent_response' and isinstance(su.get('text_delta'), str):
                delta = su['text_delta']
            elif su.get('tool_name'):
                self.reset_round()
                return
        elif isinstance(ev.get('delta'), dict) and isinstance(ev['delta'].get('text'), str):
            delta = ev['delta']['text']
        elif ev.get('type') in ('item.updated', 'item.completed') and isinstance(ev.get('item'), dict):
            it = ev['item']
            if it.get('type') == 'agent_message' and isinstance(it.get('text'), str):
                override = it['text']
        if delta is None and override is None:
            return
        preview = None
        mid_to_edit = None
        now = time.monotonic()
        with self._flush_cond:
            if self.closed or self.suppressed:
                return
            if override is not None:
                self.full_override = override
                cur_len = len(override)
            else:
                self.buf.append(delta)
                self._buf_len += len(delta)
                cur_len = self._buf_len
            if cur_len < self.min_chars:
                return
            if self.last_flush and (now - self.last_flush) < self.throttle_s:
                return
            raw = self._current_text_locked()
            if self.is_unsafe_fn(raw) or '"relay_tool"' in raw or _MEDIA_LINE_RE.search(raw) or '[[audio_as_voice]]' in raw:
                self.suppressed = True
                return
            cand = self._safe_preview(raw)
            if not cand or cand == self.last_sent:
                return
            self.last_flush = now
            self.last_sent = cand
            if self.async_flush:
                self._pending_preview = cand
                if self._worker is None or not self._worker.is_alive():
                    self._worker = threading.Thread(target=self._flush_loop, daemon=True)
                    self._worker.start()
                self._flush_cond.notify_all()
                return
            preview = cand
            mid_to_edit = self.mid
        if mid_to_edit is None:
            new_mid = self.send_fn(preview)
            with self.lock:
                if self.closed:
                    if new_mid is not None:
                        self.delete_fn(new_mid)
                    return
                self.mid = new_mid
        else:
            self.edit_fn(mid_to_edit, preview)

    def _close_and_wait_locked(self):
        self.closed = True
        self._pending_preview = None
        self._flush_cond.notify_all()
        deadline = time.monotonic() + 5.5
        while self._flushing:
            rem = deadline - time.monotonic()
            if rem <= 0:
                self._timed_out = True
                break
            self._flush_cond.wait(timeout=rem)

    def _delete_after_flush(self, mid):
        deadline = time.monotonic() + 30.0
        with self._flush_cond:
            while self._flushing:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._flush_cond.wait(timeout=rem)
        try:
            self.delete_fn(mid)
        except Exception:
            pass

    def finalize(self, final_text, can_edit_in_place=True, html_len_fn=None):
        with self._flush_cond:
            self._close_and_wait_locked()
            mid = self.mid
            self.mid = None  # final message no longer belongs to the draft
            timed_out = self._timed_out
        if mid is None:
            return False
        if timed_out:
            threading.Thread(target=self._delete_after_flush, args=(mid,), daemon=True).start()
            return False
        eff_len = html_len_fn(final_text) if html_len_fn else len(final_text or '')
        if (can_edit_in_place and final_text and eff_len <= 4050
                and not _MEDIA_LINE_RE.search(final_text) and '[[audio_as_voice]]' not in final_text):
            if self.edit_fn(mid, final_text):
                return True
        if self.async_flush:
            threading.Thread(target=self.delete_fn, args=(mid,), daemon=True).start()
        else:
            self.delete_fn(mid)
        return False

    def abort(self):
        with self._flush_cond:
            self._close_and_wait_locked()
            mid = self.mid
            self.mid = None
            timed_out = self._timed_out
        if mid is not None:
            if timed_out:
                threading.Thread(target=self._delete_after_flush, args=(mid,), daemon=True).start()
            elif self.async_flush:
                threading.Thread(target=self.delete_fn, args=(mid,), daemon=True).start()
            else:
                self.delete_fn(mid)
