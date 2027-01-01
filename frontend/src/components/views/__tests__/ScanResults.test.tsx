import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ErrorPage from '@/app/error';
import { I18nProvider } from '@/lib/i18n';
import * as api from '@/lib/api';
import type { OpsecFinding } from '@/lib/types';
import { ScanResults } from '../ScanResults';

function scanWithMessage(message: OpsecFinding['message']) {
  return {
    id: 'offline-fixture',
    target: 'example.test',
    scan_type: 'domain' as const,
    status: 'completed' as const,
    modules: [],
    results: {
      opsec: {
        score: 90,
        risk_level: 'LOW' as const,
        categories: {},
        all_findings: [{ severity: 'LOW' as const, message, deduction: 10, category: 'data_exposure' }],
      },
    },
  };
}

function results(message: OpsecFinding['message']) {
  return (
    <I18nProvider>
      <ScanResults scan={scanWithMessage(message)} onHome={() => {}} />
    </I18nProvider>
  );
}

describe('result error boundaries', () => {
  it('updates validated phone data and shows an optional reverse lookup failure separately', async () => {
    const scan = {
      ...scanWithMessage('fixture'),
      scan_type: 'phone' as const,
      results: { phone: { valid: true, carrier: 'Previous carrier' } },
    };
    const updated = {
      hlr: { status: 'ok' },
      phone: { valid: true, carrier: 'Updated carrier', reverse: null },
      phone_owner: { status: 'error' as const, error: 'Reverse lookup unavailable (timeout).' },
    };
    vi.useFakeTimers();
    try {
      vi.spyOn(api, 'startScan').mockResolvedValue({ scan_id: 'offline' });
      vi.spyOn(api, 'getScan').mockResolvedValue({ ...scan, results: updated });
      render(<I18nProvider><ScanResults scan={scan} onHome={() => {}} /></I18nProvider>);
      fireEvent.click(screen.getByRole('button', { name: 'Phone' }));
      fireEvent.click(screen.getByRole('button', { name: 'Refresh module' }));
      await act(async () => { await vi.advanceTimersByTimeAsync(2600); });
      expect(screen.getByText('Updated carrier')).toBeTruthy();
      expect(screen.getByText('Reverse lookup unavailable (timeout).')).toBeTruthy();
    } finally {
      vi.useRealTimers();
      vi.restoreAllMocks();
    }
  });

  it('keeps incomplete provider results distinct from a clean assessment', () => {
    const scan = scanWithMessage('fixture');
    render(
      <I18nProvider>
        <ScanResults scan={{ ...scan, results: {
          opsec: { ...scan.results.opsec, score: null, risk_level: 'NOT_ASSESSED', all_findings: [] },
          blackbird: { status: 'error', error: 'Provider unavailable' },
        } }} onHome={() => {}} />
      </I18nProvider>,
    );
    expect(screen.getByText('Provider unavailable')).toBeTruthy();
    expect(screen.getByText('Insufficient data for an assessment')).toBeTruthy();
    expect(screen.queryByText('No security findings')).toBeNull();
  });

  it('renders healthy findings without requesting a backend', () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('Unexpected network request'));
    render(results('Offline fixture finding'));

    expect(screen.getByText('Offline fixture finding')).toBeTruthy();
    expect(screen.queryByText('Unable to load this tab')).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('keeps valid DarkEye rows visible next to a record with null fields', () => {
    const scan = scanWithMessage('fixture');
    render(
      <I18nProvider>
        <ScanResults scan={{ ...scan, results: {
          darkeye: {
            status: 'ok',
            total: 2,
            products: [{ product: 'Breach House', status: 'ok', truncated: false, error: null }],
            records: [
              { product: 'Breach House', category: 'breach', id: null, title: null, website: null, group: null, discovered: null },
              { product: 'Breach House', category: 'ransomware', id: '77', title: 'Example Corp', group: 'akira', discovered: '2026-11-02 10:00:00' },
            ],
          },
        } }} onHome={() => {}} />
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'DarkEye' }));

    expect(screen.getByText('Example Corp')).toBeTruthy();
    expect(screen.getByText('2026-11-02')).toBeTruthy();
    expect(screen.queryByText('Unable to load this tab')).toBeNull();
  });

  it('contains a child render error and recovers when the user changes tabs', () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('Unexpected network request'));
    const onCaughtError = vi.fn();
    // A malformed backend message reaches FindingRow, where React rejects it as a child.
    render(results({ malformed: true } as unknown as string), { onCaughtError });

    expect(screen.getByText('Unable to load this tab')).toBeTruthy();
    expect(screen.getByText('An error occurred while loading this result.')).toBeTruthy();
    expect(onCaughtError).toHaveBeenCalledTimes(1);
    expect(onCaughtError.mock.calls[0][0].message).toContain('Objects are not valid as a React child');

    fireEvent.click(screen.getByRole('button', { name: 'JSON' }));
    expect(screen.queryByText('Unable to load this tab')).toBeNull();
    expect(screen.getByRole('button', { name: 'Show raw data' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Findings' }));
    expect(screen.getByText('Unable to load this tab')).toBeTruthy();
    expect(onCaughtError).toHaveBeenCalledTimes(2);
    expect(fetch).not.toHaveBeenCalled();
  });

  it('warns that a completed result could not be saved, and only then', () => {
    const notSaved = /could not be saved to history/;
    const { unmount } = render(
      <I18nProvider>
        <ScanResults scan={{ ...scanWithMessage('fixture'), save_failed: true }} onHome={() => {}} />
      </I18nProvider>,
    );
    expect(screen.getByRole('alert').textContent).toMatch(notSaved);
    unmount();

    render(results('fixture'));
    expect(screen.queryByText(notSaved)).toBeNull();
  });

  it('renders the Next error fallback and forwards its retry action', () => {
    const reset = vi.fn();
    render(<ErrorPage error={new Error('Fixture route error')} reset={reset} />);

    expect(screen.getByRole('heading', { name: 'Oops' })).toBeTruthy();
    expect(screen.getByText('Something went wrong')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(reset).toHaveBeenCalledTimes(1);
  });
});
