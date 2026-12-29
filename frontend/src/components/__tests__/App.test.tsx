import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { I18nProvider } from '@/lib/i18n';
import { getScan, startScan } from '@/lib/api';
import { App } from '../App';

vi.mock('@/lib/api', () => ({
  startScan: vi.fn(),
  getScan: vi.fn(),
  getUsage: async () => ({ limit: null }),
  getWsUrl: () => 'ws://example.test/fixture',
}));
vi.mock('../views/IdleView', () => ({ IdleView: () => <div>Ready</div> }));
vi.mock('../views/ScanResults', () => ({ ScanResults: () => <div>Finished result</div> }));
vi.mock('../Topbar', () => ({
  Topbar: ({ onHome }: { onHome: () => void }) => <button onClick={onHome}>Home</button>,
}));

class FixtureSocket {
  static latest: FixtureSocket;
  onmessage?: (event: { data: string }) => void;
  onclose?: () => void;
  constructor() { FixtureSocket.latest = this; }
  close() { this.onclose?.(); }
  sendEvent(type: string, error?: string) {
    this.onmessage?.({ data: JSON.stringify({ type, error }) });
  }
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal('WebSocket', FixtureSocket);
  vi.mocked(startScan).mockResolvedValue({ scan_id: 'fixture' });
});

afterEach(() => vi.unstubAllGlobals());

function submit() {
  render(<I18nProvider><App /></I18nProvider>);
  const input = screen.getByRole('textbox');
  fireEvent.change(input, { target: { value: 'example.test' } });
  fireEvent.submit(input.closest('form')!);
}

it('shows rejected submissions and lets the user return home', async () => {
  vi.mocked(startScan).mockRejectedValue(new Error('HTTP 429: quota reached'));
  submit();
  expect((await screen.findByRole('alert')).textContent).toContain('quota reached');
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  expect(screen.getByText('Ready')).toBeTruthy();
});

it('keeps scan_error terminal even when the server also sends _done', async () => {
  submit();
  await waitFor(() => expect(FixtureSocket.latest.onmessage).toBeDefined());
  act(() => {
    FixtureSocket.latest.sendEvent('scan_error', 'Interrupted run');
    FixtureSocket.latest.sendEvent('_done');
  });
  expect(screen.getByRole('alert').textContent).toContain('Interrupted run');
  expect(screen.queryByRole('log')).toBeNull();
  expect(getScan).not.toHaveBeenCalled();
});

it('recovers a completed scan once after a socket disconnect', async () => {
  vi.mocked(getScan).mockResolvedValue({
    id: 'fixture', target: 'example.test', scan_type: 'domain', modules: [], status: 'completed', results: {},
  });
  submit();
  await waitFor(() => expect(FixtureSocket.latest.onmessage).toBeDefined());
  act(() => FixtureSocket.latest.close());
  expect(await screen.findByText('Finished result')).toBeTruthy();
  expect(getScan).toHaveBeenCalledTimes(1);
});

it('falls back once if the socket never opens', async () => {
  vi.useFakeTimers();
  try {
    vi.mocked(getScan).mockResolvedValue({
      id: 'fixture', target: 'example.test', scan_type: 'domain', modules: [], status: 'completed', results: {},
    });
    submit();
    await act(async () => { await vi.advanceTimersByTimeAsync(12000); });
    expect(screen.getByText('Finished result')).toBeTruthy();
    expect(getScan).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});

it('ignores a late response from a previous view', async () => {
  let resolve!: (value: { scan_id: string }) => void;
  vi.mocked(startScan).mockReturnValue(new Promise(done => { resolve = done; }));
  submit();
  fireEvent.click(screen.getByRole('button', { name: 'Home' }));
  await act(async () => resolve({ scan_id: 'late' }));
  expect(screen.getByText('Ready')).toBeTruthy();
  expect(getScan).not.toHaveBeenCalled();
});

it('retries a stalled scan read after websocket disconnect', async () => {
  vi.useFakeTimers();
  try {
    vi.mocked(getScan)
      .mockImplementationOnce((_id, signal) => new Promise((_resolve, reject) => {
        const t = setTimeout(() => reject(new Error('Scan read timed out')), 10000);
        signal?.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('Aborted', 'AbortError')); }, { once: true });
      }))
      .mockResolvedValueOnce({
        id: 'fixture', target: 'example.test', scan_type: 'domain', modules: [], status: 'completed', results: {},
      });
    submit();
    await act(async () => { await Promise.resolve(); });
    expect(FixtureSocket.latest).toBeDefined();
    act(() => FixtureSocket.latest.close());
    await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText('Finished result')).toBeTruthy();
    expect(getScan).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});

it('shows a recoverable message when scan reads keep stalling', async () => {
  vi.useFakeTimers();
  try {
    vi.mocked(getScan).mockImplementation((_id, signal) => new Promise((_resolve, reject) => {
      const t = setTimeout(() => reject(new Error('Scan read timed out')), 10000);
      signal?.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('Aborted', 'AbortError')); }, { once: true });
    }));
    submit();
    await act(async () => { await Promise.resolve(); });
    expect(FixtureSocket.latest).toBeDefined();
    act(() => FixtureSocket.latest.close());
    for (let i = 0; i < 4; i++) {
      await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
      await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    }
    expect(screen.getByRole('alert').textContent).toContain('timed out');
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByText('Ready')).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
});
