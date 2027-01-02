import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { I18nProvider, STORAGE_KEY, SUPPORTED_LOCALES, type Locale } from '@/lib/i18n';
import type { NetAPIData } from '@/lib/types';
import { ScanResults } from '../ScanResults';

const LISTED: NetAPIData = {
  status: 'ok',
  target: 'www.example.test',
  target_type: 'domain',
  listed_now: true,
  listed_ever: true,
  matched_value: 'example.test',
  block_reason: 'fixture reason',
  in_top_1m: false,
  rank: null,
  lookup: {
    registrar: 'Fixture Registrar',
    registered_on: '2020-01-01',
    expires_on: '2030-01-01',
    ip: '203.0.113.10',
    asn: 64500,
    network: 'EXAMPLE-NET',
    dns_provider: 'Fixture DNS',
    ip_domains: 7,
  },
};

const ENGLISH = ['Compromised feed', 'Listed now', 'Reason', 'Matched', 'Top 1M rank', 'Not in the Top 1M', 'Network', 'DNS provider', 'Domains on this IP'];

async function openCard(netapi: NetAPIData, locale: Locale = 'en') {
  localStorage.setItem(STORAGE_KEY, locale);
  const scan = {
    id: 'offline-fixture', target: 'www.example.test', scan_type: 'domain' as const,
    status: 'completed' as const, modules: [], results: { netapi },
  };
  const { container } = render(<I18nProvider><ScanResults scan={scan} onHome={() => {}} /></I18nProvider>);
  const messages = (await import(`@/messages/${locale}.json`)).default;
  fireEvent.click(screen.getByRole('button', { name: messages.results.tabs.threats }));
  return container.textContent ?? '';
}

describe('NetAPI card', () => {
  afterEach(() => localStorage.clear());

  it('shows a confirmed verdict', async () => {
    const text = await openCard(LISTED);
    for (const label of ENGLISH) expect(text).toContain(label);
  });

  it('shows a confirmed negative', async () => {
    const text = await openCard({ status: 'ok', target_type: 'domain', listed_now: false, listed_ever: false, in_top_1m: true, rank: 11 });
    expect(text).toContain('Not listed');
    expect(text).not.toContain('Not in the Top 1M');
  });

  it.each<[string, NetAPIData]>([
    ['a rate-limited check', { status: 'rate_limited', target_type: 'domain', listed_now: null, listed_ever: null, in_top_1m: null, rank: null }],
    ['a result without flags', { status: 'ok', target_type: 'domain' }],
  ])('shows no verdict for %s', async (_name, netapi) => {
    const text = await openCard(netapi);
    expect(text).toContain('Unknown');
    expect(text).not.toContain('Not listed');
    expect(text).not.toContain('Not in the Top 1M');
  });

  it.each(SUPPORTED_LOCALES.filter(l => l !== 'en'))('leaves no English label in %s', async locale => {
    const text = await openCard(LISTED, locale);
    expect(text).toContain('Fixture Registrar');
    for (const label of ENGLISH) expect(text).not.toContain(label);
  });
});
